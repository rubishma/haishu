"""Read-only oracle for the synthetic scale fixture. No application imports.

All source rows are checked here. The large-batch API retains exceptions, not
every normal result, so this cannot establish per-row persistence of normal fees.
"""
import csv
import hashlib
import json
from contextlib import ExitStack
from pathlib import Path


def require(ok, message):
    if not ok:
        raise ValueError(message)


def _sha(path):
    digest = hashlib.sha256()
    with path.open('rb') as f:
        for block in iter(lambda: f.read(1048576), b''):
            digest.update(block)
    return digest.hexdigest()


def _one(rows, label):
    row = next(rows, None)
    require(row is not None, f'missing {label}')
    return row


def _sources(folder):
    # Separate fixture contract: no calls to the generator or accounting code.
    headers = {
        'orders': 'shop order_id item sku qty cancelled due_at',
        'items': 'shop order_id item warehouse parcel units kind',
        'parcels': 'warehouse parcel carrier track shipped_at remote proof service',
        'invoice': 'account invoice line parcel track fee amount currency bill_date',
        'controls': 'account invoice rows sum currency coverage issued',
        'rates': 'carrier service version start stop currency base remote clause',
    }
    with ExitStack() as stack:
        rows = {}
        for key, schema in headers.items():
            f = stack.enter_context((folder / (key+'.csv')).open('r', encoding='ascii', newline=''))
            rows[key] = csv.reader(f, strict=True)
            require(_one(rows[key], key) == schema.split(), f'header {key}')
        contract = _one(rows['rates'], 'rates')
        require(contract == 'C1 STD V1 2026-11-01 2026-12-01 USD 6.00 2.00 CT1'.split(), 'tariff')
        account, invoice, count, total, currency, coverage, issued = _one(rows['controls'], 'controls')
        require((account, currency, coverage, issued) == ('AC1','USD','COMPLETE','2026-11-26'), 'scope')
        n = int(count)
        require(1 <= n <= 1_000_000 and invoice.startswith(f'SC{n}-'), 'fixture identity')
        split = n // 5
        parcel_count = n - split
        order_count = parcel_count - split
        expected = {}
        monetary = {'5.00':500, '6.00':600, '7.00':700}
        raw = due = idx = more = less = zones = 0
        for i in range(1, order_count+1):
            order = _one(rows['orders'], 'order')
            require(order == ['S1',f'O{i:07}','L',f'SKU{(i-1)%50}','2' if i<=split else '1',
                              '0','2026-11-25T21:00:00-08:00'], f'order {i}')
        for j in range(1, parcel_count+1):
            parcel, track = f'P{j:07}', f'T{j:07}'
            order = f'O{j if j<=order_count else j-order_count:07}'
            item = _one(rows['items'], 'item')
            require(item == ['S1',order,'L','W1',parcel,'1','SALE'], 'allocation ' + parcel)
            p = _one(rows['parcels'], 'parcel')
            ship_day = f'2026-11-{10+(j-1)%12}'
            require(p[:5] == ['W1',parcel,'C1',track,ship_day+'T11:00:00-08:00'] and
                    p[5] in ('0','1') and p[6:] == [f'Z{j}','STD'], 'origin ' + parcel)
            zones += int(p[5])
            for fee in (('BASE','REMOTE') if p[5]=='1' else ('BASE',)):
                idx += 1
                line = f'L{idx:07}'
                charge = _one(rows['invoice'], line)
                require(charge[:6] == [account,invoice,line,parcel,track,fee] and
                        charge[7:] == ['USD',issued], 'source ' + line)
                price = 600 if fee=='BASE' else 200
                billed = monetary.get(charge[6]) if fee=='BASE' else (200 if charge[6]=='2.00' else None)
                require(billed is not None, 'amount ' + line)
                raw += billed
                due += price
                if billed != price:
                    delta = billed-price
                    more += int(delta>0)
                    less += int(delta<0)
                    expected[line] = (idx+1,parcel,track,fee,order,billed,price,delta,
                                      'EXCESS' if delta>0 else 'SHORT')
            if j % 100 == 0:
                require(more == less == j//100 and zones == j//4, f'group ending {j}')
        for key, reader in rows.items():
            require(next(reader,None) is None, f'extra {key}')
        require(idx==n and zones==split and more==less==parcel_count//100, 'distribution')
        require(raw == due and total == f'{raw//100}.00', 'control sum')
        counts = dict(orders=order_count, parcels=parcel_count, items=parcel_count,
                      invoice=idx, controls=1, rates=1)
        return invoice, counts, raw, due, more, less, expected


def _index(rows, kind):
    result = {}
    for row in rows:
        row = row.get('spec', row)
        if kind == 'charge':
            line = row['line']
        else:
            lines = row['lines']
            if isinstance(lines, str):
                lines = json.loads(lines)
            require(isinstance(lines, list) and len(lines)==1, kind+' line ownership')
            line = lines[0]
        require(line not in result, f'duplicate {kind} {line}')
        result[line] = row
    return result


def verify(folder: Path, payload: dict, tickets: list) -> dict:
    """Compare imports.payload and published job specs with the original six CSVs."""
    invoice, counts, raw, due, more, less, expected = _sources(folder)
    require(not payload['blocked'] and not payload['issues'], 'blocked or unexpected issue')
    require((payload['invoice'],payload['account'],payload['shop'],payload['as_of']) ==
            (invoice,'AC1','S1','2026-12-18'), 'payload scope')
    require(payload['counts']==counts, 'per-table counts')
    files = {}
    for name, count in counts.items():
        path = folder / (name+'.csv')
        digest = _sha(path)
        entry = payload['files'][name]
        require((entry['name'],entry['rows'],entry['bytes'],entry['sha256']) ==
                (path.name,count,path.stat().st_size,digest), 'source hash/size ' + name)
        files[path.name] = digest
    require(set(payload['files']) == set(counts), 'source manifest')
    totals = dict(raw_cents=raw, due_cents=due, delta_cents=raw-due,
                  short_cents=less*100, excess_cents=more*100, applied_cents=0, net_cents=raw)
    for k, v in totals.items():
        require(payload['summary'][k]==v, 'summary ' + k)
    findings = _index(payload['results']['findings'], 'finding')
    charges = _index(payload['results']['charges'], 'charge')
    published = _index(tickets, 'job')
    for name, data in [('findings',findings), ('charges',charges), ('jobs',published)]:
        missing = expected.keys()-data.keys()
        extra = data.keys()-expected.keys()
        require(not missing and not extra,
                f'{name} missing={len(missing)} missed_cents={len(missing)*100} extra={len(extra)}')
    keys = set()
    for line, (row,parcel,track,fee,order,bill,price,delta,code) in expected.items():
        f, c, t = findings[line], charges[line], published[line]
        require((f['parcel'],f['fee'],f['actual_cents'],f['due_cents'],f['delta_cents'],f['code']) ==
                (parcel,fee,bill,price,delta,code), 'finding ' + line)
        require((c['account'],c['invoice'],c['row'],c['parcel'],c['track'],c['fee'],
                 c['amount_cents'],c['currency']) ==
                ('AC1',invoice,row,parcel,track,fee,bill,'USD'), 'charge ' + line)
        require(json.loads(c['allocations'])==[[order,'L',1]], 'order ' + line)
        require((t['parcel'],t['fee'],t['code'],t['cap_cents'],t['orders'],t['source_rows']) ==
                (parcel,fee,code,max(0,delta),[order],[row]), 'published job ' + line)
        require(t['key'] and t['key'] not in keys, 'job identity ' + line)
        keys.add(t['key'])
    if 'tickets' in payload:
        require(_index(payload['tickets'],'preview')==published, 'preview differs from published jobs')
    return dict(ok=True, invoice=invoice, checked=counts['invoice'], counts=counts, files=files,
                normal=counts['invoice']-len(expected), excess=more, short=less, required=len(expected),
                tickets=len(published), missing=0, extra=0, missed_cents=0, largest_missed_cents=0,
                persisted_normal_rows_checked=False, **totals)
