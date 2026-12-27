"""Manual simulated outbox with independent sheet commit; no network transport."""
from psycopg.types.json import Jsonb
from .db import connect
from . import service as s

SCENARIOS={'normal','lost','offline','limited','denied','incomplete'}
ERRORS={'offline':'本地模拟断线','limited':'模拟限流','denied':'模拟权限不足','incomplete':'回查结果不完整'}

def projection(t):
    # No invoice/order numbers, names, free text, documents or local paths.
    return {'state':t['status'],'currency':'USD','approved':t['confirmed_cents'],
            'applied':t['applied_cents'],'open':t['outstanding_cents']}

def key(t):
    return s.digest(['local-v1',*s.scope(t),t['account'],t['invoice'],t['id']])

def lookup(c,t):
    link=c.execute('SELECT * FROM sync_links WHERE tenant=%s AND shop=%s AND job_id=%s',
                   (*s.scope(t),t['id'])).fetchone()
    row=c.execute('SELECT * FROM mock_sheet WHERE tenant=%s AND shop=%s AND business_key=%s',
                  (*s.scope(t),key(t))).fetchone()
    return link,row

def view(c,t):
    link,row=lookup(c,t)
    status=link['status'] if link else 'idle'
    message=link['message'] if link else '尚未同步，服务仅在本机模拟。'
    # A previous request may have died after the independent sheet commit.
    if row and (not link or link['operation']!=row['operation']):
        status,message='unknown','检测到未确认的写入，请先回查。'
    if link and status=='linked' and not row:
        status,message='unknown','关联记录不可见，暂不重发。'
    if status=='linked' and link['version']!=t['version']:
        message='工单已更新，模拟表仍为上个版本。'
    return dict(status=status,message=message,version=link['version'] if link else None,
                remote_count=int(bool(row)),writes=row['writes'] if row else 0,
                note=row['note'] if row else '')

def write_sheet(t,op):
    # This transaction intentionally commits before the local acknowledgement.
    with connect() as remote:
        remote.execute("""INSERT INTO mock_sheet(business_key,tenant,shop,operation,version,fields)
           VALUES(%s,%s,%s,%s,%s,%s)
           ON CONFLICT(business_key) DO UPDATE SET operation=excluded.operation,version=excluded.version,
                fields=excluded.fields,writes=mock_sheet.writes+1
           WHERE mock_sheet.version<excluded.version AND mock_sheet.tenant=excluded.tenant
             AND mock_sheet.shop=excluded.shop""",
           (key(t),*s.scope(t),op,t['version'],Jsonb(projection(t))))

def change(c,u,t,action,body):
    s.require(t['batch_state']=='active','历史工单只读')
    s.require(type(body.get('version')) is int and body['version']==t['version'])
    current=view(c,t)
    link,row=lookup(c,t)
    business=key(t)
    version=t['version']
    operation=s.digest([business,version,projection(t)])
    if action=='note':
        s.require(current['status']=='linked' and row,'请先核实关联')
        c.execute('UPDATE mock_sheet SET note=%s WHERE business_key=%s AND tenant=%s AND shop=%s',
                  (body['note'],business,*s.scope(t)))
        s.save_event(c,u,'sheet_note','人工更新模拟表备注',t['batch_id'],t['id'])
        return view(c,t)
    scenario=body['scenario']
    unknown=current['status']=='unknown'
    if action=='push' and unknown:
        return current
    if action=='check':
        if scenario in ERRORS or scenario=='lost' or not row:
            if link:
                operation,version=link['operation'],link['version']
            state='unknown' if unknown or row or link and link['status']=='linked' else 'blocked'
            message=ERRORS.get(scenario,'未取得完整确认')+'，未新增记录。'
        else:
            operation,version=row['operation'],row['version']
            matches=(operation==s.digest([business,version,row['fields']]) and
                     (not link or link['status']!='unknown' or operation==link['operation']))
            state='linked' if matches else 'unknown'
            message='回查成功，已关联唯一记录。' if matches else '写入凭据不一致，暂停同步。'
    elif scenario in ERRORS:
        state,message='blocked',ERRORS[scenario]+'，本次未写入。'
        if row:
            operation,version=row['operation'],row['version']
    elif row and row['version']>=version:
        s.require(row['operation']==operation and row['fields']==projection(t),'模拟表版本或内容冲突，需人工复核')
        state,message='linked','该版本已关联，未重复写入。'
    else:
        write_sheet(t,operation)
        if scenario=='lost':
            state,message='unknown','模拟表写入响应丢失，请先回查，禁止重发。'
        else:
            state,message='linked','已核对模拟表记录。'
    c.execute("""INSERT INTO sync_links(tenant,shop,job_id,business_key,operation,version,status,message)
        VALUES(%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT(job_id) DO UPDATE SET
        operation=excluded.operation,version=excluded.version,status=excluded.status,
        message=excluded.message,updated=clock_timestamp()""",
        (*s.scope(t),t['id'],business,operation,version,state,message))
    s.save_event(c,u,'sheet_'+action,message,t['batch_id'],t['id'],
                 dict(sync_state=state,source_version=version,operation=operation))
    return view(c,t)
