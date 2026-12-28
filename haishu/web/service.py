"""Transaction-scoped service functions. Scope and amount are always server derived."""
import hashlib
import json
from fastapi import HTTPException
from fastapi.encoders import jsonable_encoder
from psycopg.types.json import Jsonb

def require(condition, message='数据已变化，请刷新后重试',status=409):
    if not condition:
        raise HTTPException(status,message)

def allow(u,*roles):
    require(u['role'] in roles,'当前身份无权执行此操作',403)

def scope(u):
    return (u['tenant'],u['shop'])

def digest(payload):
    return hashlib.sha256(json.dumps(payload,sort_keys=True,allow_nan=False).encode()).hexdigest()

def save_event(c,u,op,detail,bid=None,tid=None,snapshot=None):
    c.execute('''INSERT INTO audit(tenant,shop,actor,action,detail,batch_id,ticket_id,snapshot)
                 VALUES (%s,%s,%s,%s,%s,%s,%s,%s)''',
              (*scope(u),u['name'],op,detail,bid,tid,Jsonb(jsonable_encoder(snapshot or {}))))

def atomic(c,u,key,path,body,fn):
    require(8<=len(key)<=128 and key.isascii(),'缺少有效的幂等标识',400)
    fingerprint=digest([path,body])
    c.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s,0))",('req:'+u['name']+':'+key,))
    require(not c.execute('SELECT 1 FROM tasks WHERE actor=%s AND token=%s',(u['name'],key)).fetchone(),
            '请求号已用于导入任务')
    old=c.execute('SELECT fingerprint,result FROM requests WHERE actor=%s AND token=%s',
                  (u['name'],key)).fetchone()
    if old:
        require(fingerprint==old['fingerprint'],'同一请求号不能用于不同操作')
        return old['result']
    result=jsonable_encoder(fn())
    c.execute('INSERT INTO requests(actor,token,fingerprint,result) VALUES(%s,%s,%s,%s)',
              (u['name'],key,fingerprint,Jsonb(result)))
    return result

def batch(c,u,bid,lock=False):
    b=c.execute('SELECT * FROM imports WHERE tenant=%s AND shop=%s AND id=%s'+
                (' FOR UPDATE' if lock else ''),(*scope(u),bid)).fetchone()
    require(b,'未找到该批次',404)
    return b

def rate_rows(payload):
    """Resolve the actual CSV row, also for existing snapshots without row pointers."""
    tables=payload['tables']
    if not tables:
        return {}
    packages={p['parcel']:p for p in tables['parcels']}
    # Successful resend mappings inherit their original carrier and service.
    if payload['summary'].get('corrected'):
        for r in tables['alternative']:
            if r.get('known_on','')<=payload['as_of'] and r['original'] in packages:
                packages[r['parcel']]=packages[r['original']]
    catalog={}
    for r in tables['rates']:
        catalog.setdefault((r['carrier'],r['service'],r['version']),[]).append(r)
    used={}
    for f in payload['results']['findings']:
        pid=f['parcel']
        if pid in used or not f['rate'] or pid not in packages:
            continue
        p=packages[pid]
        candidates=catalog.get((p['carrier'],p['service'],f['rate']),[])
        hits=[r['_row'] for r in candidates if r['start']<=f['ship_day']<r['stop']]
        if len(hits)==1:
            used[pid]=hits[0]
    return used


def public_batch(b):
    return {**b['payload'],'rate_rows':rate_rows(b['payload']),**{k:v for k,v in b.items() if k!='payload'},'active':b['status']=='active'}

def preview(c,u,files,data):
    require(not data['shop'] or data['shop']==u['shop'],'文件店铺不在授权范围',403)
    if data['blocked']:
        data['tables']={}
    acct,inv=data['account'],data['invoice']
    c.execute('SELECT pg_advisory_xact_lock(hashtextextended(%s,1))',
              (digest([*scope(u),acct,inv]),))
    old=c.execute("""SELECT id,as_of FROM imports WHERE tenant=%s AND shop=%s
                  AND account=%s AND invoice=%s AND status='active'""",(*scope(u),acct,inv)).fetchone()
    parent=old['id'] if old else None
    source=data['fingerprint']
    found=c.execute('SELECT id,status,parent_id FROM imports WHERE tenant=%s AND shop=%s AND fingerprint=%s',
                    (*scope(u),source)).fetchone()
    if found and found['status']=='preview' and found['parent_id']!=parent:
        # Never retarget a pending publication. Only a fresh upload may create
        # a new preview. A previously published refresh is still a replay.
        found=c.execute("""SELECT id FROM imports WHERE tenant=%s AND shop=%s AND account=%s
                      AND invoice=%s AND as_of=%s AND id>%s
                      AND (status IN ('active','history') OR parent_id=%s)
                      AND payload->>'input_fingerprint'=%s ORDER BY id DESC LIMIT 1""",
                      (*scope(u),acct,inv,data['as_of'],found['id'],parent,source)).fetchone()
        if not found:
            data['input_fingerprint']=source
            data['fingerprint']=digest(['refresh',source,parent])
    if found:
        save_event(c,u,'replay','相同核算输入，复用已有批次',found['id'])
        return dict(id=found['id'])
    data['revision']=bool(old)
    earlier=old and data['as_of']<old['as_of'].isoformat()
    status='blocked' if data['blocked'] else 'history' if earlier else 'preview'
    row=c.execute('''INSERT INTO imports(tenant,shop,account,invoice,as_of,fingerprint,status,creator,parent_id,payload)
                   VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id''',
                  (*scope(u),acct,inv,data['as_of'],data['fingerprint'],status,u['name'],
                   old['id'] if old else None, Jsonb(data))).fetchone()
    if not data['blocked']:
        for name,content in files.items():
            c.execute('INSERT INTO documents VALUES(%s,%s,%s)',(row['id'],name,content))
    save_event(c,u,'preview','导入预检 / '+status,row['id'],snapshot={
        'fingerprint':data['fingerprint'],'as_of':data['as_of'],'issues':len(data['issues'])})
    return row

def tickets(c,u,tid=None):
    cond="j.id=%s" if tid is not None else "b.status='active'"
    rows=c.execute("""SELECT j.*,b.status AS batch_state FROM job_view j JOIN imports b ON b.id=j.batch_id
                    WHERE j.tenant=%s AND j.shop=%s AND """+cond+' ORDER BY j.id DESC',
                   (*scope(u),tid) if tid is not None else scope(u)).fetchall()
    out=[]
    for j in rows:
        spec=j.pop('spec')
        out.append({**spec,**j})
    if tid is not None:
        require(out,'未找到该工单',404)
        return out[0]
    return out

def events(c,u,tid=None):
    filt=' AND ticket_id=%s' if tid is not None else ''
    return c.execute("""SELECT id,actor,action,detail,ticket_id,batch_id,created,snapshot FROM audit
                        WHERE tenant=%s AND shop=%s"""+filt+' ORDER BY id DESC'+('' if tid else ' LIMIT 500'),
                     (*scope(u),tid) if tid is not None else scope(u)).fetchall()

def summaries(c,u,before=None,limit=None):
    # The projection holds only immutable fields. Status and scope remain live.
    query="""SELECT i.id,i.account,i.invoice,i.as_of,i.created,i.status,i.parent_id,
                    p.summary,p.issues,p.blocked,p.version,p.revision,p.large
             FROM imports i JOIN import_briefs p ON p.batch_id=i.id
             WHERE i.tenant=%s AND i.shop=%s"""
    params=scope(u)
    if before is not None:
        query+=' AND i.id<%s'
        params+=(before,)
    query+=' ORDER BY i.id DESC'
    if limit is not None:
        query+=' LIMIT %s'
        params+=(limit,)
    return c.execute(query,params).fetchall()


def history(c,u,before=None,limit=50):
    require(before is None or (type(before) is int and 0<before<2**63),'无效批次游标',400)
    require(type(limit) is int and 1<=limit<=200,'每页请指定 1 至 200 条',400)
    rows=summaries(c,u,before,limit+1)
    return dict(batches=rows[:limit],next_before=rows[limit-1]['id'] if len(rows)>limit else None)


STATUSES=('open','claimed','submitted','approved','partial','closed','excluded','frozen')


def desk_page(c,u,before=None,limit=50,status='',mine=False,q=''):
    require(before is None or 0<before<2**63,'无效工单游标',400)
    require(1<=limit<=200,'每页请指定 1 至 200 条',400)
    require(not status or status in STATUSES,'无效工单状态',400)
    require(len(q)<=128 and q.isprintable(),'请缩短搜索词或去除控制字符',400)
    # Counts and rows share the route's repeatable-read snapshot. Authorize
    # against current membership, never a client-supplied shop or owner.
    base=""" FROM jobs j JOIN imports b ON (b.id,b.tenant,b.shop)=(j.batch_id,j.tenant,j.shop)
              WHERE j.tenant=%s AND j.shop=%s AND b.status='active'"""
    args=scope(u)
    stats=dict.fromkeys(STATUSES,0)
    stats.update({r['status']:r['n'] for r in c.execute(
        'SELECT j.status,count(*) n'+base+' GROUP BY j.status',args)})
    conditions=''
    if status:
        conditions+=' AND j.status=%s'
        args+=(status,)
    if mine:
        conditions+=' AND j.owner=%s'
        args+=(u['name'],)
    q=q.strip()
    if q:
        # Literal substring search, including % and _. No JSON keys or
        # unrelated fields participate in the search.
        conditions+=""" AND strpos(lower(concat_ws(chr(31),j.invoice,j.owner,j.id::text,
            j.spec->>'parcel',j.spec->>'fee',j.spec->>'reason',j.spec->>'code',
            array_to_string(ARRAY(SELECT jsonb_array_elements_text(j.spec->'orders')),','),
            array_to_string(ARRAY(SELECT jsonb_array_elements_text(j.spec->'lines')),','))),lower(%s))>0"""
        args+=(q,)
    total=(c.execute('SELECT count(*) n'+base+conditions,args).fetchone()['n']
           if mine or q else stats[status] if status else sum(stats.values()))
    if before is not None:
        conditions+=' AND j.id<%s'
        args+=(before,)
    # Limit keys first. Only that page needs the ledger aggregation in job_view.
    rows=c.execute("""WITH ids AS MATERIALIZED (SELECT j.id"""+base+conditions+"""
        ORDER BY j.id DESC LIMIT %s)
        SELECT v.*,'active'::text batch_state FROM ids JOIN job_view v ON v.id=ids.id
        ORDER BY v.id DESC""",args+(limit+1,)).fetchall()
    tickets=[]
    for row in rows[:limit]:
        spec=row.pop('spec')
        tickets.append({**spec,**row})
    return dict(tickets=tickets,total=total,stats=stats,
                next_before=tickets[-1]['id'] if len(rows)>limit else None)


def desk(c,u,summary=False):
    batches=summaries(c,u)
    return dict(batches=batches,tickets=[] if summary else tickets(c,u),events=events(c,u))

def ledger(c,tid):
    return c.execute("""SELECT a.id,a.credit,a.proof,a.amount_cents,a.actor,a.created,
                    r.allocation_id IS NOT NULL AS reversed,r.note AS reversal_note,r.actor AS reversed_by,
                    r.created AS reversed_at FROM allocations a LEFT JOIN reversals r
                    ON r.allocation_id=a.id WHERE a.job_id=%s ORDER BY a.id""",(tid,)).fetchall()

def detail(c,u,tid):
    t=tickets(c,u,tid)
    # Only this read path uses the current projection. Legacy migration
    # fixtures and all mutations continue reading the original snapshot.
    large=c.execute("""SELECT 1 FROM import_briefs p JOIN imports i ON p.batch_id=i.id
        WHERE i.tenant=%s AND i.shop=%s AND i.id=%s AND p.large
        AND p.version IN ('large-1.0.0','large-1.0.1')""",(*scope(u),t['batch_id'])).fetchone()
    # Six-file imports carry no receipt or credit files.
    funds=dict(allocations=ledger(c,tid),receipts=[],credits=[]) if large else settlement(c,u,t)
    return dict(ticket=t,events=events(c,u,tid),**funds)

def settlement(c,u,t):
    # Keep the full immutable invoice in PostgreSQL on the single-ticket path.
    row=c.execute("""SELECT payload->'candidates' AS candidates FROM imports
                     WHERE tenant=%s AND shop=%s AND id=%s""",(*scope(u),t['batch_id'])).fetchone()
    require(row,'未找到该批次',404)
    cand=row['candidates']
    a=ledger(c,t['id'])
    used={r['credit'] for r in a}
    rs=[r for r in cand['receipts'] if r['ticket_key']==t['key']]
    cs=[r for r in cand['credits'] if r['ticket_key']==t['key'] and r['credit'] not in used
        and (not t['line'] or r['ref_line']==t['line'])]
    return dict(allocations=a,receipts=rs,credits=cs)

def publish(c,u,bid,note,hook=lambda point:None):
    allow(u,'clerk','supervisor')
    b=batch(c,u,bid,True)
    require(b['status']=='preview','只有尚未发布的有效预览可以发布')
    from . import large_engine, staging
    version=large_engine.VERSION if b['payload'].get('large') else staging.VERSION
    require(b['payload'].get('version')==version,'规则已更新，请重新上传后复核')
    acct,inv=b['account'],b['invoice']
    c.execute('SELECT pg_advisory_xact_lock(hashtextextended(%s,1))',(digest([*scope(u),acct,inv]),))
    old=c.execute("""SELECT id,as_of,payload->'large' AS large FROM imports
                    WHERE tenant=%s AND shop=%s AND account=%s
                    AND invoice=%s AND status='active' FOR UPDATE""",(*scope(u),acct,inv)).fetchone()
    require(b['parent_id']==(old['id'] if old else None),'预检后基准已变更，请重新核对')
    is_large=b['payload'].get('large',False)
    require(not old or not (is_large or old['large']),'大单与现有账单之间的修订需要人工复核')
    specs={s['key']:s for s in b['payload'].get('tickets',[])}
    if old:
        allow(u,'supervisor')
        require(note,'修订需要说明理由',400)
        require(b['as_of']>=old['as_of'],'历史结果不可替换当前账单')
        jobs=c.execute('SELECT id FROM jobs WHERE batch_id=%s ORDER BY id FOR UPDATE',(old['id'],)).fetchall()
        before=None
        for j in jobs:
            t=tickets(c,u,j['id'])
            save_event(c,u,'snapshot','修订前快照 / '+note,old['id'],t['id'],t)
            spec=specs.get(t['key'])
            if t['receipt']:
                # Never carry money over a changed charge, missing receipt or altered settlement.
                cand=b['payload']['candidates']
                require(spec and spec['cap_cents']==t['cap_cents'] and sorted(spec['lines'])==sorted(t['lines'])
                        and any(r['receipt']==t['receipt'] and r['line']==t['line']
                        and r['amount_cents']==t['confirmed_cents'] and r['basis']==t['proof']
                        and r['ticket_key']==t['key'] for r in cand['receipts']),
                        '修订影响已认可事项，保留原批次并转人工复核')
                if before is None:
                    before=batch(c,u,old['id'])['payload']
                def proof_set(p):
                    def canonical(r):
                        return digest({k:v for k,v in r.items() if k not in ('_row','row','source_rows','lines')})
                    # Identical fees and clause numbers do not imply the same
                    # service, warehouse or contract period. Check source rows.
                    tables=p['tables']
                    pid=t['parcel']
                    by_parcel={r['parcel']:r for r in tables['alternative']
                               if r.get('known_on','')<=p['as_of']}
                    corrections=[]
                    while pid in by_parcel:
                        link=by_parcel.pop(pid)
                        # Omitted known_on defaults to the current as-of date.
                        corrections.append({k:v for k,v in link.items() if k!='known_on'})
                        pid=link['original']
                    parcel=next((r for r in tables['parcels'] if r['parcel']==pid),None)
                    require(parcel,'已审核包裹缺少原始依据，请人工复核')
                    shipment=corrections[0] if corrections else parcel
                    rates=[r for r in tables['rates'] if r['carrier']==parcel['carrier']
                           and r['service']==parcel['service']
                           and r['start']<=shipment['shipped_at'][:10]<r['stop']]
                    return (
                        canonical(parcel),sorted(map(canonical,rates)),sorted(map(canonical,corrections)),
                        sorted(canonical(r) for r in p['results']['findings'] if r['parcel']==t['parcel']),
                        sorted(canonical(r) for r in p['results']['charges'] if r['line'] in t['lines']),
                        sorted(canonical(r) for r in p['tables']['receipts'] if r['receipt']==t['receipt']))
                require(proof_set(before)==proof_set(b['payload']),'已审核计费依据发生变化，请人工复核')
                for a in ledger(c,t['id']):
                    if not a['reversed']:
                        def evidence(p):
                            return sorted(digest({k:v for k,v in r.items() if k!='_row'})
                                for r in p['tables']['credits'] if r['credit']==a['credit'])
                        require(evidence(before)==evidence(b['payload']),'已抵扣凭据发生变化，请人工复核')
                        require(any(r['ticket_key']==t['key'] and r['credit']==a['credit']
                          and r['amount_cents']==a['amount_cents'] and r['settlement']==a['proof']
                          and r['ref_line']==t['line'] for r in cand['credits']),
                          '已有抵扣缺失或变化，请先核对旧资金记录')
            if spec:
                state=t['status'] if t['receipt'] else ('claimed' if t['owner'] else 'open')
                c.execute('''UPDATE jobs SET batch_id=%s,spec=%s,status=%s,version=version+1,
                      submitter=CASE WHEN %s THEN submitter ELSE NULL END WHERE id=%s''',
                          (bid,Jsonb(spec),state,bool(t['receipt']),t['id']))
                specs.pop(t['key'])
                save_event(c,u,'carry','延续原工单，未确认事项重新审核',bid,t['id'],tickets(c,u,t['id']))
            else:
                c.execute("UPDATE jobs SET status='frozen',version=version+1 WHERE id=%s",(t['id'],))
        c.execute("UPDATE imports SET status='history' WHERE id=%s",(old['id'],))
    c.execute("UPDATE imports SET status='active' WHERE id=%s",(bid,))
    hook('publishing')
    if is_large:
        from . import large
        large.insert_jobs(c,u,bid,acct,inv)
        specs.clear()
    for key,spec in specs.items():
        tid=c.execute("""INSERT INTO jobs(tenant,shop,account,invoice,batch_id,identity_key,spec)
                       VALUES (%s,%s,%s,%s,%s,%s,%s) RETURNING id""",
                      (*scope(u),acct,inv,bid,key,Jsonb(spec))).fetchone()['id']
        save_event(c,u,'create',spec['reason'],bid,tid,spec)
    save_event(c,u,'publish',note or '发布预检结果，尚未核销',bid,snapshot={'prior':b['parent_id']})
    return dict(id=bid)

def change(c,u,tid,op,body):
    rights={'claim':['clerk','supervisor'],'submit':['clerk','supervisor'],'note':['clerk','supervisor','finance'],
            'return':['supervisor'],'approve':['supervisor'],'exclude':['supervisor'],
            'apply':['finance'],'reverse':['finance']}
    allow(u,*rights.get(op,[]))
    lock=c.execute('SELECT id FROM jobs WHERE tenant=%s AND shop=%s AND id=%s FOR UPDATE',
                   (*scope(u),tid)).fetchone()
    require(lock,'未找到该工单',404)
    t=tickets(c,u,tid)
    require(t['batch_state']=='active' and t['status']!='frozen','历史工单仅供查看')
    require(type(body.get('version')) is int and body['version']==t['version'])
    status,owner,submitter=t['status'],t['owner'],t['submitter']
    name=u['name']
    note=body.get('note','').strip()
    if op in ('note','submit','return','exclude','reverse'):
        require(note,'请提供处理说明',400)
    label={'note':'跟进','claim':'认领','submit':'提交审核','return':'退回','exclude':'排除',
           'approve':'批准回执','apply':'核销','reverse':'冲回'}[op]
    ref=''
    if op=='claim':
        require(status=='open')
        owner,status=name,'claimed'
    elif op=='submit':
        require(status=='claimed' and owner==name,'只能提交本人已认领的工单')
        submitter,status=name,'submitted'
    elif op in ('return','exclude','approve'):
        require(status=='submitted')
        require(name!=submitter,'提交人不能审核自己的工单',403)
        if op=='return':
            status='claimed'
        elif op=='exclude':
            status='excluded'
        else:
            r=next((r for r in settlement(c,u,t)['receipts'] if r['receipt']==body.get('receipt')),None)
            require(r and 0<r['amount_cents']<=t['cap_cents'],'请选择当前工单的有效回执')
            require(r['amount_cents']==t['cap_cents'],'部分认可尚有未决差额，转人工复核')
            c.execute('''INSERT INTO acknowledgments(job_id,tenant,shop,account,actor,receipt,line,basis,accepted)
                        VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)''',
                      (tid,*scope(u),t['account'],name,r['receipt'],r['line'],r['basis'],r['amount_cents']))
            ref=r['receipt']
            status='approved'
    elif op=='apply':
        require(status in ('approved','partial'))
        r=next((r for r in settlement(c,u,t)['credits'] if r['credit']==body.get('credit')),None)
        require(r and 0<r['amount_cents']<=t['outstanding_cents'],'贷项已使用、超额或不属于该回执')
        c.execute('''INSERT INTO allocations(job_id,tenant,shop,account,actor,credit,proof,amount_cents)
                   VALUES (%s,%s,%s,%s,%s,%s,%s,%s)''',
                  (tid,*scope(u),t['account'],name,r['credit'],r['settlement'],r['amount_cents']))
        status='closed' if r['amount_cents']==t['outstanding_cents'] else 'partial'
        ref=r['credit']+' / '+str(r['amount_cents'])+' 美分'
    elif op=='reverse':
        a=next((r for r in ledger(c,tid) if str(r['id'])==str(body.get('allocation_id'))),None)
        require(a and not a['reversed'],'不存在该笔有效核销或已冲回')
        c.execute('INSERT INTO reversals(allocation_id,actor,note) VALUES(%s,%s,%s)',(a['id'],name,note))
        status='partial' if t['applied_cents']>a['amount_cents'] else 'approved'
        ref=a['credit']+' / '+str(a['amount_cents'])+' 美分'
    c.execute('UPDATE jobs SET status=%s,owner=%s,submitter=%s,version=version+1 WHERE id=%s',
              (status,owner,submitter,tid))
    after=tickets(c,u,tid)
    save_event(c,u,op,' '.join((label,ref,note)).strip(),t['batch_id'],tid,after)
    return dict(id=tid,version=after['version'])
