"""Strict, byte-preserving import boundary for one complete USD invoice."""
import csv
import hashlib
import io
import re
import unicodedata
from datetime import date, datetime
from pathlib import Path

FIELDS = {
    'orders': 'shop order_id item sku qty cancelled due_at',
    'parcels': 'warehouse parcel carrier track shipped_at remote proof service',
    'items': 'shop order_id item warehouse parcel units kind',
    'rates': 'carrier service version start stop currency base remote clause',
    'invoice': 'account invoice line parcel track fee amount currency bill_date',
    'controls': 'account invoice rows sum currency coverage issued',
    'tracking': 'parcel track valid_from valid_to',
    'alternative': 'event parcel original track shipped_at units fee_line proof remote',
    'receipts': 'receipt account invoice line currency accepted on_date basis',
    'credits': 'credit account ref_invoice ref_line signed_amount currency effective recorded settlement',
    'reversals': 'reversal credit effective recorded proof'
}
REQUIRED = {'orders','parcels','items','invoice','controls'}


def issue(file, row, code, detail, block=False):
    return dict(file=file+'.csv', row=row, code=code, detail=detail,
                severity='BLOCK' if block else 'REVIEW')


def blocked(issues):
    return any(i.get('severity') == 'BLOCK' for i in issues)


def cents(value):
    if not re.fullmatch(r'[0-9]{1,12}(?:\.[0-9]{1,2})?', value):
        raise ValueError('金额须为非负美元数，整数部分至多 12 位，最多两位小数')
    whole, _, fraction = value.partition('.')
    return int(whole)*100 + int(fraction.ljust(2, '0'))


def day(value):
    if not re.fullmatch(r'[0-9]{4}-[0-9]{2}-[0-9]{2}', value):
        raise ValueError('日期须为 YYYY-MM-DD')
    return date.fromisoformat(value)


def invalid_text(value):
    """Reject invisible identifiers rather than silently folding them into visible keys."""
    if value.isascii():
        return not value.isprintable()
    visible = False
    for char in value:
        category = unicodedata.category(char)
        if category in ('Cc','Cf','Zl','Zp'):
            return True
        if not char.isspace() and not category.startswith('M'):
            visible = True
    return not visible and not value.isspace()


def moment(value):
    if not re.fullmatch(r'\d{4}-\d\d-\d\dT\d\d:\d\d(?::\d\d)?(?:Z|[+-][0-9]{2}:[0-5][0-9])', value):
        raise ValueError('仓库当地时间须带时区偏移')
    return datetime.fromisoformat(value.replace('Z','+00:00'))


def validate(name, row):
    blanks = {
        'orders': {'due_at'}, 'parcels': {'remote','proof','track'},
        'invoice': {'parcel','track'}, 'tracking': {'valid_to'},
        'alternative': {'proof','fee_line','original','track','remote','parcel'},
        'rates': {'clause'}
    }
    for key in FIELDS[name].split():
        x = row[key]
        if invalid_text(x):
            raise ValueError(key+' 含不可见控制符或缺少可见文本')
        if not x:
            if key in blanks.get(name, set()):
                continue
            raise ValueError(key+' 不能为空')
        if key in ('qty','cancelled','units','rows'):
            if not re.fullmatch('[0-9]{1,9}', x) or (key in ('qty','units') and not int(x)):
                raise ValueError(key+' 数量无效')
        if key in ('start','stop','bill_date','issued','valid_from','valid_to','known_on'):
            day(x)
        if key in ('shipped_at','due_at'):
            moment(x)
        if key in ('base','amount','sum') or (name=='rates' and key=='remote'):
            cents(x)
        if key=='remote' and name!='rates' and x not in ('0','1'):
            raise ValueError('remote 只能为 0、1 或留空')
    if name=='rates' and row['start']>=row['stop']:
        raise ValueError('无效价卡区间')
    if name=='tracking' and row['valid_to'] and row['valid_from']>=row['valid_to']:
        raise ValueError('无效追踪区间')
    if name=='orders' and int(row['cancelled'])>int(row['qty']):
        raise ValueError('取消量超过购买量')
    if name=='items' and row['kind'] not in ('SALE','RESEND'):
        raise ValueError('分配类型须为 SALE 或 RESEND')
    if name=='alternative' and row.get('known_on'):
        day(row['known_on'])


def load(source, invoice=None, correction=None):
    issues, tables, origins = [], {}, {}
    for name, spec in FIELDS.items():
        rows = tables[name] = []
        if name=='alternative' and not correction:
            continue
        file = (invoice if name=='invoice' else correction if name=='alternative' else None)
        p = Path(file) if file else source/(name+'.csv')
        if not p.is_file():
            if name in REQUIRED or file:
                issues.append(issue(name,0,'INCOMPLETE','缺少所需文件',True))
            continue
        raw = p.read_bytes()
        origins[name] = dict(name=p.name, sha256=hashlib.sha256(raw).hexdigest(), bytes=len(raw))
        required = set(spec.split())
        allowed = required | ({'known_on'} if name=='alternative' else set())
        reader = None
        try:
            reader = csv.reader(io.StringIO(raw.decode('utf-8-sig'), newline=''), strict=True)
            cols = next(reader, [])
            if len(set(cols))!=len(cols) or not required<=set(cols)<=allowed:
                error = '重复或不符的表头，应使用 '+spec
                issues.append(issue(name,1,'HEADER',error,True))
                continue
            for values in reader:
                i = reader.line_num
                if len(values)!=len(cols) or any(any(ord(c)<32 for c in v) for v in values):
                    issues.append(issue(name,i,'SHAPE','列数不符、换行或控制字符',True))
                    continue
                r = dict(zip(cols, (s.strip() for s in values)))
                r['_row'] = i
                if name not in ('receipts','credits') and 'currency' in r and r['currency']!='USD':
                    issues.append(issue(name,i,'CURRENCY','仅支持 USD，整批隔离',True))
                    continue
                if name not in ('receipts','credits','reversals'):
                    try:
                        validate(name,r)
                    except ValueError as err:
                        issues.append(issue(name,i,'INVALID',str(err),True))
                        continue
                rows.append(r)
            if not rows and name in REQUIRED:
                issues.append(issue(name,1,'INCOMPLETE','缺少有效明细',True))
        except (UnicodeError,csv.Error) as err:
            issues.append(issue(name,reader.line_num if reader else 0,'FORMAT',str(err),True))
        origins[name]['rows'] = len(rows)
    return tables, origins, issues


def validate_scope(tables, cutoff, problems):
    for name, fields in [('orders','shop order_id item'),('parcels','parcel'),
                         ('items','shop order_id item warehouse parcel'),
                         ('invoice','account invoice line')]:
        seen = set()
        for r in tables[name]:
            key = tuple(r[x] for x in fields.split())
            if key in seen:
                problems.append(issue(name,r['_row'],'DUPLICATE_KEY','同批业务键重复，核对来源',True))
            seen.add(key)
    for name, field in [('orders','shop'),('parcels','warehouse'),('parcels','carrier')]:
        if len({r[field] for r in tables[name]})!=1:
            problems.append(issue(name,0,'SCOPE','仅接受单店、单仓、单服务商',True))
    if len(tables['controls'])!=1:
        problems.append(issue('controls',0,'INCOMPLETE','一次仅支持一张账单的一份控制记录',True))
        return
    c = tables['controls'][0]
    lines = tables['invoice']
    for r in lines:
        if any(c[k]!=r[k] for k in ('account','invoice')) or r['bill_date']>c['issued']:
            problems.append(issue('invoice',r['_row'],'SCOPE','账户、账单号或出账日与控制记录冲突',True))
    if (c['coverage']!='COMPLETE' or c['issued']>cutoff or int(c['rows'])!=len(lines)
            or cents(c['sum'])!=sum(cents(r['amount']) for r in lines)):
        problems.append(issue('controls',c['_row'],'INCOMPLETE','核对账期、覆盖声明、行数和控制合计',True))
