"""One store, warehouse and statement. Price sale parcels once, regardless of line count."""
from collections import defaultdict
import json

from .ingest import blocked, cents, issue, moment
from .finance import settle


def fulfill(t, cutoff, errors):
    sales = {(r['shop'],r['order_id'],r['item']):r for r in t['orders']}
    packages = {r['parcel']:dict(r) for r in t['parcels']}
    units = defaultdict(int)
    sources = defaultdict(list)
    last = {}
    for r in t['items']:
        k = r['shop'],r['order_id'],r['item']
        p = packages.get(r['parcel'])
        if k not in sales or not p or p['warehouse']!=r['warehouse']:
            errors.append(issue('items',r['_row'],'BAD_REFERENCE','找不到订单行或同仓包裹',True))
            continue
        if p['shipped_at'][:10]>cutoff:
            errors.append(issue('parcels',p['_row'],'FUTURE_SHIPMENT','出库时间晚于所选时点',True))
            continue
        if r['kind']=='RESEND':
            errors.append(issue('items',r['_row'],'NEED_MAPPING','补发请使用独立更正单，避免重复加包',True))
            continue
        units[k] += int(r['units'])
        if units[k]>int(sales[k]['qty'])-int(sales[k]['cancelled']):
            errors.append(issue('items',r['_row'],'OVER_SHIPPED','销售出库件数超过应发件数',True))
        stamp = moment(p['shipped_at'])
        last[k] = max(last.get(k,stamp),stamp)
        sources[p['parcel']].append((r['order_id'], r['item'], int(r['units'])))
    for pid, p in packages.items():
        if not sources[pid]:
            errors.append(issue('parcels',p['_row'],'UNALLOCATED','包裹缺少订单行分配',True))
    out = []
    for k,r in sorted(sales.items()):
        need = int(r['qty'])-int(r['cancelled'])
        due = r['due_at']
        if not need:
            status = 'CANCELLED'
        elif not due:
            status = 'NO_DEADLINE'
        elif units[k]<need:
            # Cutoff is end of the supplied local day. No assertion about carrier pickup.
            status = 'VERIFY_WAREHOUSE' if cutoff>=due[:10] else 'PARTIAL'
        else:
            status = 'DISPATCH_LATE' if last[k]>moment(due) else 'DISPATCHED'
        out.append(dict(shop=k[0],order_id=k[1],item=k[2],required=need,
                        shipped=units[k],remaining=need-units[k],due_at=due,status=status))
    return packages, sources, out


def correct(t, cutoff, packages, sources, errors):
    """Explicit branch. Two distinct evidence references; never edit original charges."""
    applied = {}
    lines = {r['line']:r for r in t['invoice']}
    for a in t['alternative']:
        pid, origin, key = a['parcel'], a['original'], a['fee_line']
        parent, line = packages.get(origin), lines.get(key)
        refs = [v.strip() for v in a['proof'].split('+')]
        if a.get('known_on') and a['known_on']>cutoff:
            continue
        if (a['event']!='RESEND' or len(refs)!=2 or not all(refs) or refs[0]==refs[1]
                or not pid or pid in packages or not parent or not line or key in applied
                or line['parcel']!=origin or line['fee']!='BASE' or not a['track']
                or (line['track'] and line['track']!=parent['track'])
                or any(p['track']==a['track'] for p in packages.values())
                or a['shipped_at'][:10]>min(cutoff,line['bill_date'],a.get('known_on') or cutoff)
                or moment(a['shipped_at'])<moment(parent['shipped_at'])
                or len(sources[origin])!=1 or int(a['units'])>sources[origin][0][2]
                or a['remote']!='0'):
            errors.append(issue('alternative',a['_row'],'CORRECTION_PENDING',
                                '补发需唯一普通区新包、原行、仓单及独立更正映射，信息不足或冲突'))
            continue
        packages[pid] = dict(parent,event='RESEND',parcel=pid,track=a['track'],remote='0',
                             proof=refs[0],shipped_at=a['shipped_at'],_row=a['_row'])
        sources[pid] = [(*sources[origin][0][:2],int(a['units']))]
        applied[key] = a
    if len(applied)!=len([a for a in t['alternative'] if not a.get('known_on') or a['known_on']<=cutoff]):
        # A partial correction set is unsafe. Rebuild without any of the candidate mappings.
        for a in applied.values():
            packages.pop(a['parcel'])
            sources.pop(a['parcel'])
        applied.clear()
    return applied


def match(t, packages, sources, changes, errors):
    tracks = defaultdict(set)
    for pid,p in packages.items():
        if p['track']:
            tracks[p['track']].add(pid)
    for r in t['tracking']:
        p = packages.get(r['parcel'])
        if not p:
            errors.append(issue('tracking',r['_row'],'BAD_REFERENCE','追踪历史引用未知包裹',True))
        elif r['valid_from']<=p['shipped_at'][:10]<(r['valid_to'] or '9999-12-31'):
            tracks[r['track']].add(p['parcel'])
    groups, charges = defaultdict(list), []
    uncertain = False
    for r in sorted(t['invoice'],key=lambda v:v['line']):
        a = changes.get(r['line'])
        obj = a or r
        pid, track = obj['parcel'], obj['track']
        options = tracks.get(track,set())
        how = 'CORRECTED' if a else 'PARCEL'
        if not pid and len(options)==1:
            pid = next(iter(options))
            how = 'TRACK'
        if pid not in packages or (track and pid not in options):
            how = 'AMBIGUOUS' if len(options)>1 else 'UNMATCHED'
            errors.append(issue('invoice',r['_row'],how,'包裹与追踪记录不唯一、无归属或冲突'))
            pid = ''
            uncertain = True
        elif packages[pid]['shipped_at'][:10]>r['bill_date']:
            how = 'UNMATCHED'
            errors.append(issue('invoice',r['_row'],how,'收费日期早于出库日期，需确认是否预收'))
            uncertain = True
        elif r['fee'] not in ('BASE','REMOTE'):
            how = 'UNSUPPORTED_FEE'
            errors.append(issue('invoice',r['_row'],how,'不支持的收费类型，保留原始行'))
            uncertain = True
        else:
            groups[pid,r['fee']].append(r)
        charges.append(dict(account=r['account'],invoice=r['invoice'],line=r['line'],
                            row=r['_row'],source_parcel=r['parcel'],source_track=r['track'],
                            parcel=pid,track=track,fee=r['fee'],amount=r['amount'],
                            amount_cents=cents(r['amount']),currency='USD',bill_date=r['bill_date'],
                            method=how,proof=a['proof'] if a else '',revision=1,
                            allocations=json.dumps(sorted(sources.get(pid,[])),ensure_ascii=False)))
    return groups, charges, uncertain


def price(t, packages, groups, errors, uncertain):
    findings, limits = [], {}
    by_service = defaultdict(list)
    for r in t['rates']:
        by_service[r['carrier'],r['service']].append(r)
    for pid,p in sorted(packages.items()):
        ship = p['shipped_at'][:10]
        rates = [v for v in by_service[p['carrier'],p['service']] if v['start']<=ship<v['stop']]
        rate = rates[0] if len(rates)==1 else None
        reason = ('RATE_MISSING' if not rates else 'RATE_OVERLAP' if len(rates)>1 else
                  'CLAUSE_MISSING' if not rate['clause'] else '')
        for fee in ('BASE','REMOTE'):
            rows = groups.get((pid,fee),[])
            code = reason
            if fee=='REMOTE':
                if p['remote']=='0' and p['proof'] and not rows:
                    continue
                if not p['proof'] or not p['remote']:
                    code = code or 'ZONE_MISSING'
            if code:
                errors.append(issue('parcels' if 'event' not in p else 'alternative',p['_row'],code,
                                    pid+' / '+fee+' 缺唯一适用价卡、条款或区域证明'))
            actual = sum(cents(r['amount']) for r in rows)
            due = None if code else (0 if fee=='REMOTE' and p['remote']=='0' else cents(rate[fee.lower()]))
            delta = None if due is None or uncertain else actual-due
            if not code:
                code = ('AMBIGUOUS' if uncertain else 'EXCESS' if delta>0 else 'SHORT' if delta<0 else 'OK')
            if code=='EXCESS':
                for r in rows:
                    limits[r['account'],r['invoice'],r['line']] = (pid+':'+fee,delta)
            findings.append(dict(parcel=pid,fee=fee,ship_day=ship,actual_cents=actual,due_cents=due,
                                 delta_cents=delta,code=code,rate=rate['version'] if rate else '',
                                 clause=rate['clause'] if rate else '',zone_proof=p['proof'],
                                 lines=json.dumps([r['line'] for r in rows],ensure_ascii=False),
                                 source_rows=','.join(str(r['_row']) for r in rows)))
    # Missing tariff / area evidence suspends recognition for the entire parcel.
    held = {f['parcel'] for f in findings if f['due_cents'] is None}
    if held:
        for group, rows in groups.items():
            if group[0] in held:
                for row in rows:
                    limits.pop((row['account'],row['invoice'],row['line']), None)
    return findings, limits


def calculate(t, cutoff, errors):
    packages, sources, fulfillment = fulfill(t, cutoff, errors)
    if blocked(errors):
        return {}, {}
    changes = correct(t, cutoff, packages, sources, errors)
    groups, charges, uncertain = match(t, packages, sources, changes, errors)
    findings, limits = price(t, packages, groups, errors, uncertain)
    if blocked(errors):
        return {}, {}
    versions = {(f['parcel'],f['fee']):f['rate'] for f in findings}
    for c in charges:
        c['rate'] = versions.get((c['parcel'],c['fee']),'')
    if any(i['code']=='CORRECTION_PENDING' for i in errors):
        limits.clear()
    balances, extra, totals = settle(t,cutoff,limits)
    errors.extend(extra)
    raw = sum(c['amount_cents'] for c in charges)
    incomplete = uncertain or any(f['due_cents'] is None for f in findings)
    due = None if incomplete else sum(f['due_cents'] for f in findings)
    excess = sum(f['delta_cents'] for f in findings if f['code']=='EXCESS')
    short = -sum(f['delta_cents'] for f in findings if f['code']=='SHORT')
    confirmed = totals['confirmed_cents']
    if incomplete:
        status = '待补证'
    elif errors:
        status = '待复核'
    elif short or excess>(confirmed or 0):
        status = '待核实'
    elif confirmed is None:
        status = '排除' if changes else '正常'
    elif totals['reversed']:
        status = '重开'
    elif not totals['outstanding_cents']:
        status = '结清'
    elif totals['applied_cents']:
        status = '部分抵扣'
    else:
        status = '待抵扣'
    if errors or incomplete:
        for row in balances:
            if row['status']=='结清':
                row['status']='待复核'
    summary = dict(raw_cents=raw,due_cents=due,delta_cents=None if incomplete else raw-due,
                   net_cents=raw-totals['applied_cents'],excess_cents=excess,short_cents=short,
                   unresolved_cents=sum(c['amount_cents'] for c in charges
                                        if c['method'] in ('UNMATCHED','AMBIGUOUS','UNSUPPORTED_FEE')),
                   status=status,corrected=len(changes),**totals)
    return summary, dict(charges=charges,findings=findings,balances=balances,fulfillment=fulfillment)
