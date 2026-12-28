"""Durable work queue: short claims, fenced execution, one commit per visible result."""
import base64
import hashlib
import os
import secrets
import time
import threading
import sys
import psycopg
from fastapi import HTTPException
from psycopg.types.json import Jsonb
from . import service as s, staging
from .db import connect, HOME, HERE

FIELDS='id,kind,actor,status,attempts,last_error,http_code,batch_id,created,updated'
LIMIT=3
LEASE=8


def rule_stamp():
    # A code change or old unmarked task forces full staging. Nothing here
    # depends on customer data, a running connection, or an in-memory ledger.
    paths=[HERE.parent/name for name in ('__init__.py','ingest.py','pricing.py','finance.py')]
    return s.digest([hashlib.sha256(path.read_bytes()).hexdigest() for path in paths+[HERE/'staging.py']])


RULE_STAMP=rule_stamp()


def completed_preview(c,job):
    # Signature covers as_of and every byte of each named attachment. Never
    # reuse a pending preview: its parent may have moved since validation.
    if job['kind']!='preview' or job['payload'].get('_rules')!=RULE_STAMP:
        return None
    return c.execute("""SELECT i.id FROM tasks t JOIN imports i
        ON (i.tenant,i.shop,i.id)=(t.tenant,t.shop,t.batch_id)
        WHERE t.tenant=%s AND t.shop=%s AND t.signature=%s
        AND t.kind='preview' AND t.status='done' AND t.payload->>'_rules'=%s
        AND i.status IN ('active','history') AND i.payload->>'version'=%s
        ORDER BY t.id DESC LIMIT 1""",
        (*s.scope(job),job['signature'],RULE_STAMP,staging.VERSION)).fetchone()

def enqueue(c,u,key,kind,payload):
    s.allow(u,'clerk','supervisor')
    s.require(key.isascii() and 8<=len(key)<=128,'需要请求号',400)
    signature=s.digest([kind,payload])
    c.execute('SELECT pg_advisory_xact_lock(hashtextextended(%s,0))',('req:'+u['name']+':'+key,))
    old=c.execute('SELECT id,signature,tenant,shop FROM tasks WHERE actor=%s AND token=%s',(u['name'],key)).fetchone()
    if old:
        s.require(s.scope(old)==s.scope(u) and old['signature']==signature,'请求号已用于不同内容')
        return dict(id=old['id'])
    s.require(not c.execute('SELECT 1 FROM requests WHERE actor=%s AND token=%s',(u['name'],key)).fetchone(),
              '请求号已用于其他操作')
    if kind=='publish':
        b=c.execute('SELECT parent_id,status FROM imports WHERE tenant=%s AND shop=%s AND id=%s',
                    (*s.scope(u),payload['id'])).fetchone()
        s.require(b,'未找到该批次',404)
        if b['parent_id'] and b['status']=='preview':
            s.allow(u,'supervisor')
    elif kind=='preview':
        payload=dict(payload,_rules=RULE_STAMP)
        cached=completed_preview(c,dict(tenant=u['tenant'],shop=u['shop'],kind=kind,
                                        payload=payload,signature=signature))
        if cached:
            # Enqueue a reference through the same lease/retry protocol. The
            # original successful task retains the exact bytes by signature.
            payload=dict(_rules=RULE_STAMP,as_of=payload['as_of'],reused=cached['id'])
    return c.execute("""INSERT INTO tasks(tenant,shop,actor,kind,token,signature,payload)
        VALUES(%s,%s,%s,%s,%s,%s,%s) RETURNING id""",
        (*s.scope(u),u['name'],kind,key,signature,Jsonb(payload))).fetchone()

def task(c,u,tid):
    row=c.execute('SELECT '+FIELDS+' FROM tasks WHERE tenant=%s AND shop=%s AND id=%s',
        (*s.scope(u),tid)).fetchone()
    s.require(row,'任务不存在',404)
    return row

def retry(c,u,tid):
    s.allow(u,'supervisor')
    task(c,u,tid)
    r=c.execute("""UPDATE tasks SET status='queued',attempts=0,lease=NULL,lease_until=NULL,
        last_error='',http_code=NULL,next_at=now(),updated=clock_timestamp()
        WHERE id=%s AND status='failed' AND http_code=503 RETURNING id""",(tid,)).fetchone()
    s.require(r,'仅可重试已耗尽次数的暂时故障')
    s.save_event(c,u,'retry','主管重新排队任务 #'+str(tid))
    return r

def monitor(c,u):
    scope=s.scope(u)
    counts=c.execute("""SELECT status,count(*) n FROM tasks WHERE tenant=%s AND shop=%s GROUP BY status""",scope)
    counter=dict.fromkeys(('queued','running','retry','failed','done'),0)
    counter.update({r['status']:r['n'] for r in counts})
    info=c.execute("""SELECT max(updated) FILTER(WHERE status='done' AND kind='publish') last_success,
        coalesce(extract(epoch FROM now()-min(created) FILTER(WHERE status IN ('queued','running','retry')))::int,0)
        oldest_seconds FROM tasks WHERE tenant=%s AND shop=%s""",scope).fetchone()
    health=c.execute("""SELECT max(heartbeat) heartbeat,coalesce(max(heartbeat)>now()-interval '10 seconds',false)
        worker_alive FROM worker_health""").fetchone()
    anomalies=c.execute("""SELECT count(*) n FROM job_view WHERE tenant=%s AND shop=%s AND
        (outstanding_cents<0 OR applied_cents<0 OR (status='closed' AND outstanding_cents IS DISTINCT FROM 0)
         OR (status='partial' AND NOT coalesce(applied_cents>0 AND outstanding_cents>0,false))
         OR (confirmed_cents IS NULL AND status='approved'))""",scope).fetchone()['n']
    rows=c.execute('SELECT '+FIELDS+""" FROM tasks WHERE tenant=%s AND shop=%s
        ORDER BY (status='failed' AND http_code=503) DESC,updated DESC LIMIT 100""",scope).fetchall()
    return dict(**info,**health,counts=counter,anomalies=anomalies,tasks=rows)

def claim(c,seconds=LEASE):
    c.execute("""UPDATE tasks SET status='failed',http_code=503,last_error='租约超时，重试已耗尽',
        updated=clock_timestamp(),lease=NULL,lease_until=NULL
        WHERE status='running' AND lease_until<now() AND attempts>=%s""",(LIMIT,))
    return c.execute("""WITH candidate AS (SELECT id FROM tasks WHERE
        ((status IN ('queued','retry') AND next_at<=now()) OR (status='running' AND lease_until<now()))
        AND attempts<%s ORDER BY next_at,id FOR UPDATE SKIP LOCKED LIMIT 1)
        UPDATE tasks t SET status='running',lease=%s,lease_until=now()+%s*interval '1 second',
        attempts=attempts+1,updated=clock_timestamp() FROM candidate WHERE t.id=candidate.id RETURNING t.*""",
        (LIMIT,secrets.token_hex(16),seconds)).fetchone()

def once(hook=lambda point:None,seconds=LEASE):
    with connect() as c:
        job=claim(c,seconds)
        replay=completed_preview(c,job) if job else None
    if not job:
        return False
    tid=job['id']
    try:
        hook('claim')
        payload=job['payload']
        if job['kind']=='preview':
            if not replay:
                if 'reused' in payload:
                    # Rules may have changed between enqueue and claim. Reload
                    # exact source bytes, never an equivalent reordered batch.
                    with connect() as c:
                        prior=c.execute('''SELECT payload FROM tasks WHERE tenant=%s AND shop=%s
                            AND kind='preview' AND status='done' AND signature=%s
                            AND payload ? 'files' ORDER BY id LIMIT 1''',
                            (*s.scope(job),job['signature'])).fetchone()
                    s.require(prior,'请核对原任务后重新上传')
                    payload=prior['payload']
                raw={k:base64.b64decode(v,validate=True) for k,v in payload['files'].items()}
            hook('read')
            if not replay:
                data=staging.stage(raw,payload['as_of'])
            hook('calculated')
        with connect() as c:
            locked=c.execute("""SELECT id FROM tasks WHERE id=%s AND status='running' AND lease=%s
                 AND lease_until>clock_timestamp() FOR UPDATE""",(tid,job['lease'])).fetchone()
            if not locked:
                return True
            u=c.execute('SELECT name,role,tenant,shop FROM members WHERE name=%s',(job['actor'],)).fetchone()
            s.require(u and s.scope(u)==s.scope(job),'授权范围已改变',403)
            s.allow(u,'clerk','supervisor')
            if replay:
                # The same lease fence and current membership checks protect
                # the replay receipt and audit event as a fresh calculation.
                s.save_event(c,u,'replay','原件、时点和规则完全相同，复用已核验批次',replay['id'])
                result=replay
            elif job['kind']=='preview':
                result=s.preview(c,u,raw,data)
            else:
                result=s.publish(c,u,payload['id'],payload['note'],hook=hook)
            hook('before_commit')
            c.execute("""UPDATE tasks SET status='done',batch_id=%s,last_error='',http_code=200,
                      updated=clock_timestamp(),lease=NULL,lease_until=NULL WHERE id=%s""",(result['id'],tid))
        hook('after_commit')
    except Exception as err:
        business=isinstance(err,HTTPException)
        temporary=isinstance(err,(psycopg.OperationalError,TimeoutError))
        again=temporary and job['attempts']<LIMIT
        message=err.detail if business else ('暂时故障，核对后重试' if temporary else '任务失败，请核对数据与运行日志')
        code=err.status_code if business else 503 if temporary else 409
        print('task',tid,'attempt',job['attempts'],type(err).__name__,flush=True)
        with connect() as c:
            c.execute("""UPDATE tasks SET status=%s,last_error=%s,http_code=%s,lease=NULL,lease_until=NULL,
                updated=clock_timestamp(),next_at=now()+%s*interval '1 second'
                WHERE id=%s AND status='running' AND lease=%s""",
                ('retry' if again else 'failed',message,code,2**(job['attempts']-1),tid,job['lease']))
    return True

def run():
    flag=HOME/('stop-worker-'+os.environ['HS_LAUNCH'])
    # The supervisor holds the only writer. EOF also stops orphan workers on Windows.
    ended=threading.Event()
    def parent():
        try:
            os.read(sys.stdin.fileno(),1)
        finally:
            ended.set()
    threading.Thread(target=parent,daemon=True).start()
    last=0
    while not flag.exists() and not ended.is_set():
        try:
            if time.monotonic()-last>1:
                with connect() as c:
                    c.execute("""INSERT INTO worker_health VALUES(1,now())
                       ON CONFLICT(id) DO UPDATE SET heartbeat=now()""")
                last=time.monotonic()
            if not once():
                time.sleep(.22)
        except psycopg.Error as err:
            print('worker',type(err).__name__,flush=True)
            time.sleep(1)
    flag.unlink(missing_ok=True)

if __name__=='__main__':
    run()
