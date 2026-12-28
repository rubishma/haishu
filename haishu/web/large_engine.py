"""Disk-backed accounting for a complete six-file USD shipment snapshot.

The caller owns an isolated temporary folder and the original files. Only
exceptions, their source rows, rates and controls go into the Web payload.
No remote services, application database or shared temporary state.
"""
import csv
import hashlib
import json
import re
import sqlite3
from bisect import bisect_right
from contextlib import closing
from functools import lru_cache
from pathlib import Path

from ..ingest import FIELDS, cents, day, invalid_text, moment, validate
from .staging import REASONS, _hash

VERSION = 'large-1.0.1'
MAX_ROWS = 1_000_000
MAX_FINDINGS = 20_000
MAX_GROUP = 256
MAX_EVIDENCE = 64 * 1024 * 1024
MAX_LINKS = 50_000
KEYS = {'orders': 'order_id,item', 'parcels': 'parcel',
        'items': 'parcel,order_id,item', 'invoice': 'line'}
COLUMNS = {k: FIELDS[k].split() for k in (*KEYS, 'rates', 'controls')}
INVALID = re.compile(r'[\x00-\x1f\x7f]').search
NUMBER = re.compile('[0-9]{1,9}').fullmatch


def _rows(folder, name, files):
    """One bounded physical line per row. The small import forbids embedded controls too."""
    path = folder / (name+'.csv')
    cols = COLUMNS[name]
    limit = {'controls': 1, 'rates': 500}.get(name, MAX_ROWS)
    nullable = {'orders': {'due_at'}, 'parcels': {'track'}, 'invoice': {'track'}}.get(name, set())
    digest = hashlib.sha256()
    n = size = 0
    with path.open('rb', buffering=262144) as src:
        while True:
            raw = src.readline(16385)
            if not raw:
                break
            n += 1
            if len(raw) > 16384 or n > limit+1:
                raise ValueError(f'{name}.csv:{n} 行长或行数超过大单限制')
            size += len(raw)
            digest.update(raw)
            line = raw.decode('utf-8' if n > 1 else 'utf-8-sig')
            fields = next(csv.reader([line], strict=True))
            if len(fields) != len(cols) or INVALID(line.rstrip('\r\n')):
                raise ValueError(f'{name}.csv:{n} 列数或控制字符异常')
            # The ASCII path is already checked by INVALID. Use the same
            # Unicode evidence policy as ordinary uploads before stripping.
            if not line.isascii() and any(invalid_text(v) for v in fields):
                raise ValueError(f'{name}.csv:{n} 字段含不可见字符')
            if n == 1:
                if set(fields) != set(cols):
                    raise ValueError(f'{name}.csv 表头重复或不符合模板')
                header = fields
                continue
            row = dict(zip(header, map(str.strip, fields)))
            if any(len(v) > 256 or (not v and k not in nullable) for k, v in row.items()):
                raise ValueError(f'{name}.csv:{n} 缺必要字段或长度超过 256')
            row['_row'] = n
            yield row
    if n < 2:
        raise ValueError(f'{name}.csv 为空或缺少明细')
    files[name] = dict(name=path.name, rows=n-1, bytes=size, sha256=digest.hexdigest())


def _catalog(rates):
    index = {}
    for r in rates:
        validate('rates', r)
        if r['currency'] != 'USD':
            raise ValueError('价卡仅支持 USD')
        index.setdefault((r['carrier'], r['service']), []).append(r)
    for key, rows in index.items():
        rows.sort(key=lambda r: r['start'])
        if any(a['stop'] > b['start'] for a, b in zip(rows, rows[1:])):
            raise ValueError('同渠道同一日期对应多张价卡')
        index[key] = ([r['start'] for r in rows], rows)
    return index


def _load(db, folder, cutoff, shop, control, rates, files):
    # Bound caches to this invocation. No row cache survives this request.
    timestamp = lru_cache(4096)(moment)
    date = lru_cache(4096)(day)
    money = lru_cache(4096)(cents)
    raw = 0
    warehouse = carrier = None

    def checked(name):
        nonlocal warehouse, carrier, raw
        for r in _rows(folder, name, files):
            error = None
            if name == 'orders':
                if (r['shop'] != shop or not NUMBER(r['qty']) or not NUMBER(r['cancelled'])
                        or not int(r['qty']) or int(r['cancelled']) > int(r['qty'])):
                    error = '店铺或订单件数无效'
                if r['due_at']:
                    timestamp(r['due_at'])
            elif name == 'parcels':
                timestamp(r['shipped_at'])
                ship = r['shipped_at'][:10]
                warehouse = warehouse or r['warehouse']
                carrier = carrier or r['carrier']
                if warehouse != r['warehouse'] or carrier != r['carrier']:
                    error = '一次只接受单仓单服务商'
                elif r['remote'] not in ('0','1') or ship > min(control['issued'], cutoff):
                    error = '区域标记或出库时间无效'
                starts, rows = rates.get((carrier, r['service']), ((), ()))
                pos = bisect_right(starts, ship)-1
                if pos < 0 or ship >= rows[pos]['stop']:
                    error = '缺出库日有效价卡'
                else:
                    r['_aux'] = rows[pos]['_row']
            elif name == 'items':
                if (r['kind'] != 'SALE' or r['shop'] != shop or r['warehouse'] != warehouse
                        or not NUMBER(r['units']) or not int(r['units'])):
                    error = '仅接受授权店铺同仓 SALE 正整数分配'
            else:
                date(r['bill_date'])
                if (r['account'] != control['account'] or r['invoice'] != control['invoice']
                        or r['currency'] != 'USD' or r['fee'] not in ('BASE','REMOTE')
                        or r['bill_date'] > control['issued']):
                    error = '账户、账单、币种、费项或出账日不符'
                r['_aux'] = money(r['amount'])
                raw += r['_aux']
            if error:
                raise ValueError(f"{name}.csv:{r['_row']} {error}")
            yield r

    for name, key in KEYS.items():
        fields = COLUMNS[name] + ['_row']
        if name in ('invoice','parcels'):
            fields.append('_aux')
        schema = ','.join(k + (' INTEGER' if k.startswith('_') else ' TEXT') for k in fields)
        db.execute(f'CREATE TABLE {name} ({schema}, PRIMARY KEY({key})) WITHOUT ROWID')
        try:
            db.executemany(f'INSERT INTO {name} VALUES (:{",:".join(fields)})', checked(name))
        except sqlite3.IntegrityError as exc:
            raise ValueError(f'{name}.csv 业务键重复，已阻断整单') from exc
    if int(control['rows']) != files['invoice']['rows'] or raw != cents(control['sum']):
        raise ValueError('整单行数或控制合计不符')
    db.execute('CREATE INDEX by_order ON items(order_id,item)')
    db.execute('CREATE INDEX by_parcel ON invoice(parcel,fee)')
    if db.execute('''SELECT 1 FROM items i LEFT JOIN orders o USING(order_id,item)
          LEFT JOIN parcels p USING(parcel) WHERE o.item IS NULL OR p.parcel IS NULL LIMIT 1''').fetchone():
        raise ValueError('订单分配引用未知订单行或包裹')
    if db.execute('''SELECT 1 FROM orders o LEFT JOIN items i USING(order_id,item)
          GROUP BY o.order_id,o.item HAVING o.qty-o.cancelled != coalesce(sum(i.units),0) LIMIT 1''').fetchone():
        raise ValueError('完整 SALE 快照的分配量与应发件数不一致')
    if db.execute('''SELECT 1 FROM parcels p WHERE NOT EXISTS
          (SELECT 1 FROM items i WHERE i.parcel=p.parcel) LIMIT 1''').fetchone():
        raise ValueError('包裹没有销售分配')
    return raw


def _fingerprint(db, cutoff, shop, tables):
    """Canonical key order on disk. Delimiters cannot occur in validated fields."""
    h = hashlib.sha256()
    h.update(_hash([VERSION, cutoff, shop]).encode())
    for name, cols in COLUMNS.items():
        h.update((name+'\n').encode())
        if name in KEYS:
            rows = db.execute(f'SELECT {",".join(cols)} FROM {name} ORDER BY {KEYS[name]}')
        else:
            rows = sorted(tuple(r[k] for k in cols) for r in tables[name])
        for row in rows:
            h.update(('\x1f'.join(row)+'\n').encode())
    return h.hexdigest()


def _expand(db, rates, tables, results, tickets, pid, fee, actual, due, rate_row, seen):
    """Fetch bounded evidence for one exception, including entirely absent charges."""
    def fetch(sql, *args):
        cur = db.execute(sql, args)
        keys = [d[0] for d in cur.description]
        rows = [dict(zip(keys, row)) for row in cur.fetchmany(MAX_GROUP+1)]
        if len(rows) > MAX_GROUP:
            raise ValueError('单组异常的分配或收费行超过 256')
        return rows

    def append(bucket, row):
        seen['bytes'] += len(json.dumps(row, ensure_ascii=False).encode())+2
        if seen['bytes'] > MAX_EVIDENCE:
            raise ValueError('异常证据展开超过 64 MiB')
        bucket.append(row)

    p, = fetch('SELECT * FROM parcels WHERE parcel=?', pid)
    p.pop('_aux')
    parts = fetch('SELECT * FROM items WHERE parcel=? ORDER BY order_id,item', pid)
    lines = fetch('SELECT * FROM invoice WHERE parcel=? AND fee=? ORDER BY line', pid, fee)
    seen['links'] += max(len(lines),1)*len(parts)
    if seen['links'] > MAX_LINKS:
        raise ValueError('异常收费行与分配关联超过限制')
    if pid not in seen['parcels']:
        seen['parcels'].add(pid)
        append(tables['parcels'], p)
        for part in parts:
            append(tables['items'], part)
            k = part['order_id'], part['item']
            if k in seen['orders']:
                continue
            seen['orders'].add(k)
            o, = fetch('SELECT * FROM orders WHERE order_id=? AND item=?', *k)
            append(tables['orders'], o)
            need = int(o['qty'])-int(o['cancelled'])
            status = 'NO_DEADLINE'
            if o['due_at']:
                deadline = moment(o['due_at'])
                instants = db.execute('''SELECT p.shipped_at FROM items i JOIN parcels p USING(parcel)
                      WHERE i.order_id=? AND i.item=?''', k)
                status = 'DISPATCH_LATE' if any(moment(r[0]) > deadline for r in instants) else 'DISPATCHED'
            append(results['fulfillment'], dict(shop=o['shop'], order_id=k[0], item=k[1],
                   required=need, shipped=need, remaining=0, due_at=o['due_at'], status=status))

    rate = rates[rate_row-2]
    allocations = json.dumps([[r['order_id'],r['item'],int(r['units'])] for r in parts], ensure_ascii=False)
    for r in lines:
        amount = r.pop('_aux')
        append(tables['invoice'], r)
        append(results['charges'], dict(account=r['account'],invoice=r['invoice'],line=r['line'],
               row=r['_row'],source_parcel=pid,source_track=r['track'],parcel=pid,track=r['track'],
               fee=fee,amount=r['amount'],amount_cents=amount,currency='USD',bill_date=r['bill_date'],
               method='PARCEL',proof='',revision=1,allocations=allocations,rate=rate['version']))
    delta = actual-due
    code = 'EXCESS' if delta > 0 else 'SHORT'
    ids = [r['line'] for r in lines]
    refs = [r['_row'] for r in lines]
    append(results['findings'], dict(parcel=pid,fee=fee,ship_day=p['shipped_at'][:10],actual_cents=actual,
           due_cents=due,delta_cents=delta,code=code,rate=rate['version'],clause=rate['clause'],
           zone_proof=p['proof'],lines=json.dumps(ids,ensure_ascii=False),source_rows=','.join(map(str,refs))))
    append(tickets, dict(key=_hash(['finding',pid,fee]),parcel=pid,fee=fee,code=code,
           cap_cents=max(0,delta),lines=ids,orders=sorted({r['order_id'] for r in parts}),
           reason=REASONS[code],source_rows=refs))


def _price(db, tables, files, results, tickets, raw):
    # The control was checked with Python integers before any SQLite money SUM.
    groups = db.execute('''SELECT p.parcel,p._aux,p.remote,count(i.line),
        sum(CASE WHEN i.fee='BASE' THEN i._aux ELSE 0 END),
        sum(CASE WHEN i.fee='REMOTE' THEN i._aux ELSE 0 END),
        max(CASE WHEN (i.track<>'' AND i.track<>p.track) OR i.bill_date<substr(p.shipped_at,1,10)
                 THEN 1 ELSE 0 END)
        FROM parcels p LEFT JOIN invoice i USING(parcel) GROUP BY p.parcel''')
    rates = tables['rates']
    due_by_row = {r['_row']:(cents(r['base']),cents(r['remote'])) for r in rates}
    seen = dict(parcels=set(), orders=set(), bytes=0, links=0)
    n = billed = excess = short = 0
    for pid, rate_row, remote, count, base, extra, conflict in groups:
        if conflict:
            raise ValueError('追踪号不一致或收费早于出库')
        n += count
        base_due, zone_due = due_by_row[rate_row]
        if remote == '0':
            zone_due = 0
        billed += base_due + zone_due
        if billed > 2**53-1:
            raise ValueError('应计合计超过页面精确整数范围')
        if base == base_due and extra == zone_due:
            continue
        for fee, actual, due in [('BASE',base,base_due),('REMOTE',extra,zone_due)]:
            delta = actual-due
            if not delta:
                continue
            if len(tickets) >= MAX_FINDINGS:
                raise ValueError('整单异常超过 20000 组')
            excess += max(0,delta)
            short += max(0,-delta)
            _expand(db,rates,tables,results,tickets,pid,fee,actual,due,rate_row,seen)
    if n != files['invoice']['rows']:
        raise ValueError('存在未关联包裹的收费行')
    if raw-billed != excess-short:
        raise ValueError('逐组核算与控制合计不一致')
    return dict(raw_cents=raw,due_cents=billed,delta_cents=raw-billed,net_cents=raw,
                excess_cents=excess,short_cents=short,unresolved_cents=0,
                status='待核实' if tickets else '正常',corrected=0,confirmed_cents=None,
                applied_cents=0,outstanding_cents=None,reversed=False)


def calculate(folder: Path, as_of: str, shop: str) -> dict:
    """Read a fresh private assembly, with a disposable SQLite index in the same folder."""
    folder = Path(folder)
    files, tickets = {}, []
    tables = {k: [] for k in FIELDS}
    results = dict(charges=[],findings=[],balances=[],fulfillment=[])
    try:
        day(as_of)
        if not shop or {p.name for p in folder.glob('*.csv')} != {k+'.csv' for k in COLUMNS}:
            raise ValueError('大单只接受授权店铺和六份完整 CSV 模板')
        control, = tables['controls'] = list(_rows(folder,'controls',files))
        validate('controls',control)
        if control['coverage'] != 'COMPLETE' or control['currency'] != 'USD' or control['issued'] > as_of:
            raise ValueError('需完整 USD 账单且不得晚于核算时点')
        tables['rates'] = list(_rows(folder,'rates',files))
        catalog = _catalog(tables['rates'])
        path = folder/'large.sqlite'
        path.touch(exist_ok=False)
        with closing(sqlite3.connect(str(path))) as db:
            db.executescript('PRAGMA cache_size=-32768; PRAGMA temp_store=FILE; BEGIN;')
            raw = _load(db,folder,as_of,shop,control,catalog,files)
            fingerprint = _fingerprint(db,as_of,shop,tables)
            summary = _price(db,tables,files,results,tickets,raw)
            db.commit()
    except (OSError, csv.Error, sqlite3.Error, UnicodeError, TypeError, OverflowError) as exc:
        raise ValueError('大单输入或本机索引异常，核对模板和可用空间') from exc
    return dict(shop=shop, account=control['account'], invoice=control['invoice'], as_of=as_of,
                version=VERSION, fingerprint=fingerprint, summary=summary, results=results,
                tables=tables, tickets=sorted(tickets,key=lambda t:t['key']), issues=[],
                candidates=dict(receipts=[],credits=[],reversals=[]), blocked=False,files=files,
                counts={k:v['rows'] for k,v in files.items()})
