"""Read-only evidence selection and deterministic rendering. No model or text execution."""
from . import service as s

MODES=('template','mock','offline','invalid')
LABELS={'raw':'争议组实收','due':'争议组应计','accepted':'已批准','applied':'有效核销','open':'待抵扣'}

def money(n):
    return f'${n//100:,}.{n%100:02d}'

def decide(x):
    if x['allowed'] is not True:
        return '拒绝', ['无权读取'], None
    raw,due,approved,paid=(x.get(k) for k in ('raw','due','accepted','applied'))
    if any(a is not None and (type(a) is not int or a<0) for a in (raw,due,approved,paid)):
        return '拒绝',['金额格式冲突'],None
    if (approved is not None and paid is not None and paid>approved or
        approved is not None and due is not None and raw is not None and raw-due!=approved or
        approved and paid is not None and x.get('status')!=('closed' if paid==approved else 'partial' if paid else 'approved')):
        return '拒绝',['凭证金额或状态相互矛盾'],None
    gaps=[]
    if raw is None:
        gaps.append('缺有效原始收费行')
    if due is None:
        gaps.append('缺有效价卡、条款或区域证明')
    if not x.get('receipt') or not approved:
        gaps.append('需有效认可回执及主管批准')
    if paid is None or paid and not x.get('credit'):
        gaps.append('缺有效贷项或抵扣凭据')
    if gaps:
        return '补证',gaps,None
    return '完整',[],approved-paid

def selection(mode,ids,verdict):
    # The simulated planner sees identifiers and permitted intent only.
    if mode=='offline':
        return None
    if mode=='invalid':
        return {'intent':verdict,'ids':ids+['unverified']}
    return {'intent':verdict,'ids':list(reversed(ids))}

def draft(x,refs,mode='template',planner=selection):
    verdict,gaps,remaining=decide(x)
    if verdict=='拒绝':
        return dict(facts=[],draft=dict(mode='template',text='无法出具说明，请核对权限和证据。',
            verdict=verdict,gaps=gaps,refs=[],fallback=mode!='template',open_cents=None))
    facts={}
    for k,n in (('raw',x.get('raw')),('due',x.get('due')),('accepted',x.get('accepted')),
                ('applied',x.get('applied')),('open',remaining)):
        if n is None or not refs.get(k) or k in ('accepted','applied','open') and verdict!='完整':
            continue
        facts[k]=dict(id=k,label=LABELS[k],value=money(n),refs=list(dict.fromkeys(refs[k])))
    if verdict=='完整' and set(facts)!=set(LABELS):
        return dict(facts=[],draft=dict(mode='template',text='依据不全，请核查原单。',verdict='补证',
            gaps=['缺少可定位的原始行'],refs=[],fallback=mode!='template',open_cents=None))
    ids=list(facts)
    use_mock=False
    if mode!='template':
        choice=planner(mode,ids.copy(),verdict)
        use_mock=(type(choice) is dict and set(choice)=={'intent','ids'} and choice['intent']==verdict and
            type(choice['ids']) is list and all(type(k) is str for k in choice['ids']) and
            sorted(choice['ids'])==sorted(ids))
        if use_mock:
            ids=choice['ids']
    pieces=[facts[k]['label']+' '+facts[k]['value'] for k in ids]
    text='，'.join(pieces)+('。' if pieces else '')
    if verdict=='补证':
        text+='依据不足，暂不确认抵扣。'
    elif remaining:
        text+='仍有未抵扣余额，请核对剩余结算凭证，暂不结清。'
    else:
        text+='按当前有效核销流水已结清。'
    links=list(dict.fromkeys(r for k in ids for r in facts[k]['refs']))
    return dict(facts=list(facts.values()),draft=dict(mode='mock' if use_mock else 'template',
        text=text,verdict=verdict,gaps=gaps,refs=links,fallback=mode!='template' and not use_mock,
        open_cents=remaining))

def explain(c,u,t,mode):
    from .large import ticket_batch
    b=ticket_batch(c,u,t['batch_id'],t)['payload']
    tables=b['tables']
    def rows(src,predicate):
        return [src+'.csv:'+str(r['_row']) for r in tables.get(src,[]) if predicate(r)]
    f=next((r for r in b['results']['findings'] if r['parcel']==t['parcel'] and r['fee']==t['fee']),{})
    invoice=rows('invoice',lambda r:r['line'] in t['lines'])
    used=s.rate_rows(b)
    rates=rows('rates',lambda r:r['_row']==used.get(t['parcel']))
    def mapped(r):
        return b['summary'].get('corrected') and r.get('known_on','')<=b['as_of']
    packages=rows('parcels',lambda r:r['parcel']==t['parcel'])+rows('alternative',
             lambda r:mapped(r) and r['parcel']==t['parcel'])
    receipt=rows('receipts',lambda r:r['receipt']==t['receipt'] and r['line']==t['line']
                 and r['basis']==t['proof'] and r['on_date']<=b['as_of'])
    ledger=s.ledger(c,t['id'])
    credits=[]
    valid=True
    for item in ledger:
        if item['reversed']:
            continue
        evidence=rows('credits',lambda r:r['credit']==item['credit'] and r['settlement']==item['proof']
                      and r['ref_line']==t['line'] and r['recorded']<=b['as_of'])
        valid=valid and bool(evidence)
        credits.extend(evidence+['ledger:'+str(item['id'])])
    refs=dict(raw=invoice,due=rates+packages,accepted=receipt,applied=credits or receipt,
              open=receipt+credits)
    x=dict(allowed=True,status=t['status'],raw=f.get('actual_cents'),
           due=f.get('due_cents') if rates and packages else None,
           accepted=t['confirmed_cents'],applied=t['applied_cents'],receipt=bool(receipt),credit=valid)
    if t['code']!='EXCESS' or t['status']=='excluded':
        reason={'SHORT':'实收低于应计，核对漏列或跨期。','ZONE_MISSING':'缺少区域凭证。',
                'RATE_MISSING':'缺少适用价卡。','RATE_OVERLAP':'存在多份适用价卡。'}.get(t['code'],'待人工核验原件。')
        if t['status']=='excluded':
            reason='该事项已排除，不计入抵扣。'
        return dict(facts=[],draft=dict(mode='template',text=reason,verdict='补证',refs=invoice+rates,
                     gaps=[],fallback=False,open_cents=None))
    result=draft(x,refs,mode)
    d=result['draft']
    # Separate full invoice context from the fee group and the settlement ledger.
    summary=b['summary']
    if not b.get('large') and d['verdict']!='拒绝' and summary.get('due_cents') is not None:
        basis=rows('invoice',lambda r:True)+rows('controls',lambda r:True)
        applied_rates=set(used.values())
        due_refs=rows('rates',lambda r:r['_row'] in applied_rates)+rows('parcels',lambda r:True)+rows('alternative',mapped)
        for k,label,v,source in [('invoice_raw','账单原额',summary['raw_cents'],basis),
                                 ('invoice_due','账单应计',summary['due_cents'],due_refs)]:
            result['facts'].append(dict(id=k,label=label,value=money(v),refs=source))
        d['text']='单据截至 '+b['as_of']+'，账单原额 '+money(summary['raw_cents'])+'，应计 '+money(summary['due_cents'])+'。'+d['text']
    return result
