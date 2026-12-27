"""Web upload boundary. Never books a receipt, credit, or reversal."""
import hashlib
import json
import tempfile
from collections import defaultdict
from pathlib import Path

from .. import VERSION
from ..ingest import FIELDS, blocked, cents, day, issue, load, validate_scope
from ..pricing import calculate

NAMES = frozenset(k+'.csv' for k in FIELDS)
FILE_LIMIT = 2 * 1024 * 1024
TOTAL_LIMIT = 8 * 1024 * 1024
ROW_LIMIT = 20_000
REASONS = {
    'EXCESS': '实收超过合同应计，核对原行、补发和服务商回执。',
    'SHORT': '实收低于应计，核对是否漏列或跨期出账。',
    'AMBIGUOUS': '收费无法唯一归属，先核对追踪号、包裹及完整覆盖范围。',
    'RATE_MISSING': '缺少出库当日适用的价卡。',
    'RATE_OVERLAP': '同日多份价卡有效，需核对适用版本。',
    'ZONE_MISSING': '缺区域依据，请补充偏远区或普通区证明。',
    'CLAUSE_MISSING': '价卡缺少对应合同条款。',
}
IDS = {'receipts':'receipt', 'credits':'credit', 'reversals':'reversal'}


def _hash(obj):
    canonical = json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(',', ':'))
    return hashlib.sha256(canonical.encode('utf-8')).hexdigest()


def _check_upload(files, issues):
    total = 0
    for name, data in files.items():
        if name not in NAMES:
            issues.append(issue('upload', 0, 'FILE_NAME', '文件名须与模板完全一致', True))
            continue
        if not isinstance(data, bytes) or not data or len(data) > FILE_LIMIT:
            issues.append(issue(name[:-4], 0, 'FILE_SIZE', '限非空 CSV，每份不超过 2 MiB', True))
            continue
        total += len(data)
        if b'\0' in data or max(data.count(b'\n'), data.count(b'\r')) > ROW_LIMIT+1:
            issues.append(issue(name[:-4], 0, 'FILE_FORMAT', '禁止空字符或超长表', True))
    if total > TOTAL_LIMIT:
        issues.append(issue('upload', 0, 'TOTAL_SIZE', '整批不得超过 8 MiB', True))


def _attachment_limit(tables, issues):
    # The engine attaches an order-allocation list to each matching charge. Bound
    # its expansion even when both input files are individually small.
    sizes = defaultdict(int)
    for row in tables['items']:
        value = [row['order_id'], row['item'], int(row['units'])]
        sizes[row['parcel']] += len(json.dumps(value,ensure_ascii=False).encode('utf-8')) + 2
    via_track = defaultdict(int)
    for source in ('parcels','tracking'):
        for row in tables[source]:
            tr = row['track']
            via_track[tr] = max(via_track[tr],sizes[row['parcel']])
    total = 0
    for row in tables['invoice']:
        total += sizes[row['parcel']] if row['parcel'] else via_track[row['track']]
        if total > TOTAL_LIMIT:
            issues.append(issue('invoice',row['_row'],'LINK_LIMIT',
                                '包裹关联明细展开后超过 8 MiB，请缩小演练范围',True))
            return


def _project(tables, as_of, issues):
    """Validate all financial rows first. Shared references require separate allocation proof."""
    summary, result = calculate(tables, as_of, issues)
    if blocked(issues):
        return summary, result
    by_proof = defaultdict(set)
    for r in tables['credits']:
        if r['recorded'] <= as_of and r['settlement']:
            by_proof[r['settlement']].add(r['credit'])
    held = {k for k,ids in by_proof.items() if len(ids)>1}
    if not held:
        return summary, result
    # Quarantine the complete identity, even when a revision changed the proof field.
    ids = set().union(*(by_proof[proof] for proof in held))
    safe = []
    issues.clear()
    for r in tables['credits']:
        if r['recorded']<=as_of and r['credit'] in ids:
            issues.append(issue('credits',r['_row'],'SHARED_PROOF',
                                '结算依据对应多张贷项，须补充逐笔分配证据'))
        else:
            safe.append(r)
    return calculate(dict(tables,credits=safe), as_of, issues)


def _tickets(tables, results, issues):
    found = {}
    orders = defaultdict(set)
    for charge in results['charges']:
        for order_id, _, _ in json.loads(charge['allocations']):
            orders[charge['parcel']].add(order_id)
    held = {f['parcel'] for f in results['findings'] if f['due_cents'] is None}
    mapping_pending = any(p['code']=='CORRECTION_PENDING' for p in issues)
    for f in results['findings']:
        code, pid, fee = f['code'], f['parcel'], f['fee']
        if code == 'OK':
            continue
        cap = f['delta_cents'] if code=='EXCESS' else 0
        reason = REASONS[code]
        if cap and (pid in held or mapping_pending):
            cap = 0
            reason += '同包缺证或更正未决，暂停财务确认。'
        key = _hash(['finding', pid, fee])
        found[key] = dict(key=key, parcel=pid, fee=fee, code=code, cap_cents=cap,
                          lines=json.loads(f['lines']), orders=sorted(orders[pid]), reason=reason)

    # Do not coalesce unrelated held documents just because they share one error code.
    for err in issues:
        src = err['file'][:-4]
        if src not in (*IDS, 'invoice','alternative'):
            continue
        doc = tables[src][err['row']-2]
        field = {'invoice':'line','alternative':'fee_line','credits':'ref_line',
                 'receipts':'line'}.get(src)
        line = doc.get(field,'')
        uid = doc.get(IDS.get(src,'line')) or line
        key = _hash(['review', src, uid or doc.get('parcel',''), err['code']])
        found[key] = dict(key=key, parcel=doc.get('parcel',''), fee=doc.get('fee',src),
                          code=err['code'], cap_cents=0, lines=[line] if line else [],
                          reason=err['detail'] + (' · '+uid if uid else ''))
    return [found[k] for k in sorted(found)]


def _candidates(tables, results, tickets, issues, as_of):
    """Only surface unique, active evidence accepted by the core's dated projection."""
    out = {name:[] for name in IDS}
    eligible = {line:t['key'] for t in tickets if t['cap_cents']>0 for line in t['lines']}
    # Core rejects bad rows with their physical line number, including duplicate revisions.
    # Exclude by identity, too: an exact replay of a rejected row must not be accepted.
    suspended = set()
    denied = defaultdict(set)
    for problem in issues:
        src = problem['file'][:-4]
        if src in IDS:
            row = tables[src][problem['row']-2]
            denied[src].add(row[IDS[src]])
            if src=='reversals':
                suspended.add(row['credit'])
    valid = {}
    for src, uid in IDS.items():
        date_col = 'on_date' if src=='receipts' else 'recorded'
        valid[src] = {r[uid]:r for r in tables[src]
                      if r[date_col]<=as_of and r[uid] not in denied[src]}
    links = {}
    for b in results['balances']:
        link = b['account'], b['invoice'], b['line']
        r = valid['receipts'].get(b['receipt'])
        k = eligible.get(b['line'])
        if r and k:
            links[link] = k
            out['receipts'].append(dict(r, ticket_key=k, amount_cents=b['confirmed_cents']))
    reversed_by_credit = {r['credit']:r for r in valid['reversals'].values()}
    for uid, r in sorted(valid['credits'].items()):
        k = links.get((r['account'], r['ref_invoice'], r['ref_line']))
        if not k:
            continue
        amount = cents(r['signed_amount'][1:])
        undo = reversed_by_credit.get(uid)
        if undo:
            out['reversals'].append(dict(undo, ticket_key=k, amount_cents=amount))
        elif uid not in suspended:
            out['credits'].append(dict(r, ticket_key=k, amount_cents=amount))
    return out


def stage(files: dict, as_of: str) -> dict:
    """Parse a single snapshot from exact template filenames, with no persistent side effects."""
    issues = []
    tables = {k:[] for k in FIELDS}
    origins, summary = {}, {}
    results = {k:[] for k in ('findings','charges','balances','fulfillment')}
    try:
        day(as_of)
    except (ValueError, TypeError):
        issues.append(issue('upload',0,'DATE','请选择有效的核算日期',True))
    _check_upload(files,issues)
    if not blocked(issues):
        with tempfile.TemporaryDirectory(prefix='haishu-stage-') as root:
            folder = Path(root)
            for name, data in files.items():
                (folder/name).write_bytes(data)
            alt = folder/'alternative.csv' if 'alternative.csv' in files else None
            tables, origins, issues = load(folder,correction=alt)
    if not blocked(issues):
        for row in tables['alternative']:
            row['known_on'] = row.get('known_on') or as_of
        for name, rows in tables.items():
            # Limit high-fanout template joins and pathological individual values.
            if len(rows) > (500 if name in ('rates','alternative') else ROW_LIMIT):
                issues.append(issue(name,0,'ROW_LIMIT','超过本地演示表行数上限',True))
            for r in rows:
                if any(len(v)>256 for v in r.values() if isinstance(v,str)):
                    issues.append(issue(name,r['_row'],'FIELD_LIMIT','单个字段超过 256 字符',True))
                    break
        validate_scope(tables,as_of,issues)
    if not blocked(issues):
        _attachment_limit(tables,issues)
    if not blocked(issues):
        summary, result = _project(tables,as_of,issues)
        results.update(result)
    for err in issues:
        err.setdefault('severity','REVIEW')
    control = (tables['controls'] or [{}])[0]
    account, invoice = control.get('account',''), control.get('invoice','')
    shop = (tables['orders'] or [{}])[0].get('shop','')
    canonical = {k:sorted(_hash({col:v for col,v in row.items() if col!='_row'})
                          for row in rows) for k,rows in tables.items()}
    failure = blocked(issues)
    fingerprint = _hash([VERSION,as_of,canonical]) if not failure else _hash(
        ['BLOCKED',as_of,sorted((n,hashlib.sha256(data).hexdigest())
                                for n,data in files.items() if isinstance(data,bytes))])
    tickets = [] if failure else _tickets(tables,results,issues)
    candidates = ({k:[] for k in IDS} if failure else
                  _candidates(tables,results,tickets,issues,as_of))
    return dict(tables=tables, files=origins, issues=issues, summary=summary,
                results=results, blocked=failure, fingerprint=fingerprint,
                account=account, invoice=invoice, shop=shop, as_of=as_of,
                version=VERSION, tickets=tickets, candidates=candidates)
