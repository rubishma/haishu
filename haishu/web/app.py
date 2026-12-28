"""Loopback HTTP boundary. Each mutation and its idempotency record share one transaction."""
import os
import base64
import csv
import io
import time
from . import tasks, bridge, advice, large, reads
from fastapi import Body
from fastapi.responses import StreamingResponse
import json
import hashlib
import secrets
import hmac
from typing import List
from datetime import date,datetime,timezone
import psycopg
import uvicorn
from fastapi import FastAPI, Request, Response, Form, File, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from .db import ROOT, HERE, HOME, connect, password
from . import staging, service as s

STARTED=datetime.now(timezone.utc)
PORT=int(os.environ.get('HS_PORT',8731))
HOST=f'127.0.0.1:{PORT}'
COOKIE=f'haishu_{PORT}'
SAMPLE=ROOT/'outputs'/'第一阶段_v1.0_20261226'/'复现'/'单据'
app=FastAPI(docs_url=None,redoc_url=None,openapi_url=None)
app.mount('/static',StaticFiles(directory=HERE/'static'))

def error(code,msg):
    return JSONResponse({'detail':msg},status_code=code)

@app.middleware('http')
async def boundary(req,call_next):
    h=req.headers
    if h.get('host')!=HOST or (req.method!='GET' and h.get('origin')!='http://'+HOST):
        return error(403,'请从本机工作台操作')
    if req.method=='POST':
        size=h.get('content-length','')
        limit=9*1024*1024 if req.url.path in ('/api/preview','/api/tasks') else 16384
        if req.url.path=='/api/large':
            limit=65536
        elif req.url.path.startswith('/api/large/') and '/parts/' in req.url.path:
            limit=large.CHUNK
            if h.get('content-type')!='application/octet-stream':
                return error(415,'请使用二进制分片')
        if 'transfer-encoding' in h or not size.isdecimal() or len(size)>9 or int(size)>limit:
            return error(413,'请求超出大小限制')
    res=await call_next(req)
    res.headers.update({'Cache-Control':'no-store','X-Content-Type-Options':'nosniff',
        'Content-Security-Policy':"default-src 'self'; frame-ancestors 'none'; object-src 'none'; base-uri 'none'",
        'Referrer-Policy':'no-referrer'})
    return res

@app.exception_handler(RequestValidationError)
async def invalid(req,exc):
    return error(422,'请核对上传格式与必填字段')

@app.exception_handler(psycopg.IntegrityError)
async def conflict(req,exc):
    return error(409,'凭据重复或金额不符合约束，请刷新后复核')

@app.exception_handler(psycopg.OperationalError)
async def unavailable(req,exc):
    return error(503,'数据库暂不可用，请先核对操作历史再重试')

def token(text):
    return hashlib.sha256(text.encode()).hexdigest()

def valid(text,limit=1000):
    return isinstance(text,str) and len(text)<=limit and '\x00' not in text and all(
        not 0xd800<=ord(ch)<=0xdfff for ch in text)

def identity(c,req):
    data=c.execute("""SELECT m.name,m.role,m.tenant,m.shop,x.csrf FROM members m
        JOIN sessions x USING(name) WHERE token=%s AND expires>now()""",
        (token(req.cookies.get(COOKIE,'')),)).fetchone()
    s.require(data,'请先登录',401)
    csrf=data.pop('csrf')
    if req.method=='POST':
        s.require(hmac.compare_digest(req.headers.get('X-CSRF','').encode(),csrf.encode()),'会话校验失败',403)
    return data,csrf

def mutate(c,req,u,body,fn):
    return s.atomic(c,u,req.headers.get('Idempotency-Key',''),req.url.path,body,fn)

@app.get('/')
def home():
    return FileResponse(HERE/'static'/'index.html')

@app.get('/health')
def health():
    return dict(instance=HOME.name,launch=os.environ['HS_LAUNCH'])

@app.get('/ready')
def readiness():
    # Anonymous probe discloses no identities, balances, task contents or secrets.
    try:
        with reads.reader() as c:
            row=c.execute("""SELECT coalesce(bool_and(has_table_privilege(
                    current_user,to_regclass('public.'||relation),'SELECT')),false)
                 AND count(to_regclass('public.'||relation))=5 AS schema_ok,
                 EXISTS(SELECT 1 FROM worker_health
                        WHERE heartbeat >= %s AND heartbeat>now()-interval '10 seconds') AS recent
                 FROM unnest(ARRAY['imports','jobs','large_parts','import_briefs','ticket_evidence'])
                 AS required(relation)""",
                 (STARTED,)).fetchone()
        ok=bool(row['schema_ok'] and row['recent'])
        return JSONResponse(dict(ready=ok,database=True,schema=bool(row['schema_ok']),
                                 worker=row['recent']),status_code=200 if ok else 503)
    except psycopg.Error:
        return JSONResponse(dict(ready=False,database=False,schema=False,worker=False),status_code=503)


@app.post('/api/login')
def login(req:Request,body:dict,res:Response):
    name,pw=body.get('name'),body.get('password')
    s.require(valid(name,64) and valid(pw,256),'登录信息不完整',400)
    with connect() as c:
        u=c.execute('SELECT * FROM members WHERE name=%s',(name,)).fetchone()
        stored=u.pop('password_hash') if u else 'unknown:0'
        verified=hmac.compare_digest(password(pw,stored.split(':')[0]),stored)
        s.require(u and verified,'账号或口令不正确',401)
        raw,csrf=secrets.token_urlsafe(32),secrets.token_urlsafe(24)
        c.execute('DELETE FROM sessions WHERE expires<=now() OR token=%s',(token(req.cookies.get(COOKIE,'')),))
        c.execute("INSERT INTO sessions VALUES (%s,%s,%s,now()+interval '8 hours')",(token(raw),name,csrf))
        res.set_cookie(COOKIE,raw,httponly=True,samesite='strict',max_age=28800)
        return dict(user=u,csrf=csrf)

@app.get('/api/me')
def me(req:Request):
    with connect() as c:
        u,csrf=identity(c,req)
        return dict(user=u,csrf=csrf)

@app.post('/api/logout')
def logout(req:Request,res:Response):
    with connect() as c:
        identity(c,req)
        c.execute('DELETE FROM sessions WHERE token=%s',(token(req.cookies[COOKIE]),))
        res.delete_cookie(COOKIE)
        return {}

@app.get('/api/desk')
def desk(req:Request,summary:bool=False):
    with reads.reader() as c:
        data=s.desk(c,identity(c,req)[0],summary)
        return Response(json.dumps(data,default=lambda v:v.isoformat(),ensure_ascii=False,
                                   separators=(',',':'),allow_nan=False),media_type='application/json')

@app.get('/api/desk/page')
def desk_page(req:Request,before:int=None,limit:int=50,status:str='',mine:bool=False,q:str=''):
    with reads.reader() as c:
        u=identity(c,req)[0]
        keys=[k for k,_ in req.query_params.multi_items()]
        s.require(len(keys)==len(set(keys)) and set(keys)<={'before','limit','status','mine','q'},
                  '无效或重复的筛选条件',400)
        return s.desk_page(c,u,before,limit,status,mine,q)


@app.get('/api/history')
def history(req:Request,before:int=None,limit:int=50):
    with reads.reader() as c:
        return s.history(c,identity(c,req)[0],before,limit)


def upload_actor(c,req):
    u=identity(c,req)[0]
    s.allow(u,'clerk','supervisor')
    return u


@app.post('/api/large')
def start_large(req:Request,body:dict):
    with connect() as c:
        u=upload_actor(c,req)
        large.manifest(body)
        return mutate(c,req,u,body,lambda:large.begin(c,u,body))


@app.get('/api/large/{uid}')
def progress(req:Request,uid:int):
    with connect() as c:
        return large.status(c,large.session(c,upload_actor(c,req),uid))


@app.post('/api/large/{uid}/parts/{name}/{part}')
def put_part(req:Request,uid:int,name:str,part:int,raw:bytes=Body(...,media_type='application/octet-stream')):
    with connect() as c:
        u=upload_actor(c,req)
        row=large.session(c,u,uid,True)
        digest=hashlib.sha256(raw).hexdigest()
        return mutate(c,req,u,dict(digest=digest),lambda:large.add(c,row,name,part,raw,digest))


@app.post('/api/large/{uid}/finish')
def finish_large(req:Request,uid:int,body:dict):
    with connect() as c:
        u=upload_actor(c,req)
        s.require(not body,'不接受更改清单',400)
        row=large.session(c,u,uid,True)
        return mutate(c,req,u,body,lambda:large.finish(c,u,row))


def batch_response(data):
    # The payload came from JSONB. Only database metadata needs date conversion.
    return JSONResponse({k:v.isoformat() if isinstance(v,date) else v for k,v in data.items()})

@app.get('/api/batches/{bid}')
def batch(req:Request,bid:int,ticket:int=None):
    with reads.reader() as c:
        u=identity(c,req)[0]
        record=(s.batch(c,u,bid) if ticket is None else
                large.ticket_batch(c,u,bid,s.tickets(c,u,ticket)))
        return batch_response(s.public_batch(record))

@app.get('/api/tickets/{tid}')
def ticket(req:Request,tid:int):
    with reads.reader() as c:
        return s.detail(c,identity(c,req)[0],tid)

@app.get('/api/batches/{bid}/files/{name}')
def document(req:Request,bid:int,name:str):
    with connect() as c:
        u=identity(c,req)[0]
        s.require(name in staging.NAMES,'未找到原件',404)
        row=c.execute("""SELECT d.raw FROM documents d JOIN imports b ON b.id=d.batch_id
                     WHERE b.id=%s AND d.name=%s AND b.tenant=%s AND b.shop=%s""",
                     (bid,name,*s.scope(u))).fetchone()
        if not row and name in large.NAMES:
            source=large.source(c,u,bid)
            if source:
                return StreamingResponse(large.download(source['id'],name),media_type='application/octet-stream',
                        headers={'Content-Disposition':f'attachment; filename="{name}"'})
        s.require(row,'未找到原件',404)
        return Response(row['raw'],media_type='application/octet-stream',
                        headers={'Content-Disposition':f'attachment; filename="{name}"'})

@app.get('/api/batches/{bid}/export')
def export(req:Request,bid:int):
    with connect() as c:
        u=identity(c,req)[0]
        source=large.source(c,u,bid)
        if source:
            record=c.execute('SELECT status,as_of FROM imports WHERE id=%s AND tenant=%s AND shop=%s',
                             (bid,*s.scope(u))).fetchone()
            s.require(record['status'] in ('active','history'),'仅可导出已发布或历史账单')
            s.save_event(c,u,'export','导出分片原收费行，金额单位美分',bid)
            return StreamingResponse(large.download(source['id'],'invoice.csv',(u['shop'],record['as_of'])),
                    media_type='text/csv',headers={'Content-Disposition':f'attachment; filename="batch-{bid}.csv"'})
        b=s.batch(c,u,bid)
        s.require(b['status'] in ('history','active'),'仅可导出已发布或历史账单')
        buf=io.StringIO()
        w=csv.writer(buf,quoting=csv.QUOTE_ALL)
        w.writerow(['shop','invoice','line','parcel','fee','currency','amount_cents','as_of'])
        def cell(value):
            value=str(value)
            return "'"+value if value.lstrip().startswith(('=','+','-','@')) else value
        for r in b['payload']['results']['charges']:
            w.writerow([u['shop'],cell(b['invoice']),cell(r['line']),cell(r['parcel']),cell(r['fee']),
                       'USD',r['amount_cents'],b['as_of']])
        s.save_event(c,u,'export','导出原收费行，金额单位美分',bid)
        return Response(buf.getvalue().encode('utf-8-sig'),media_type='text/csv',
                        headers={'Content-Disposition':f'attachment; filename="batch-{bid}.csv"'})

@app.get('/api/monitor')
def monitoring(req:Request):
    with connect() as c:
        c.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
        return tasks.monitor(c,identity(c,req)[0])

@app.get('/api/tasks/{tid}')
def get_task(req:Request,tid:int):
    with connect() as c:
        return tasks.task(c,identity(c,req)[0],tid)

@app.post('/api/tasks/{tid}/retry')
def retry_task(req:Request,tid:int,body:dict):
    with connect() as c:
        u=identity(c,req)[0]
        s.require(not body,'不接受任务内容修改',400)
        return mutate(c,req,u,body,lambda:tasks.retry(c,u,tid))

def wait_result(req,tid,preview=False):
    deadline=time.monotonic()+14
    while time.monotonic()<deadline:
        with connect() as c:
            u=identity(c,req)[0]
            job=tasks.task(c,u,tid)
            if job['status']=='done':
                bid=job['batch_id']
                return batch_response(s.public_batch(s.batch(c,u,bid))) if preview else dict(id=bid)
            if job['status']=='failed':
                s.require(False,job['last_error'],job['http_code'])
        time.sleep(.18)
    s.require(False,'任务 #'+str(tid)+' 仍待确认，请从运行监控回查，勿重复提交',503)

@app.post('/api/tasks')
@app.post('/api/preview')
def preview(req:Request,as_of:str=Form(...),sample:str=Form('false'),files:List[UploadFile]=File(None)):
    with connect() as c:
        u=identity(c,req)[0]
        s.allow(u,'clerk','supervisor')
        try:
            s.require(date.fromisoformat(as_of).isoformat()==as_of,'日期格式无效',400)
        except ValueError:
            s.require(False,'日期格式无效',400)
        s.require(sample in ('true','false') and bool(files)!=(sample=='true'),'请选择一种导入方式',400)
        if files:
            s.require(len({f.filename for f in files})==len(files) and all(
                f.filename in staging.NAMES for f in files),'请使用不重复的模板文件名',400)
            raw={f.filename:f.file.read() for f in files}
        else:
            raw={p.name:p.read_bytes() for p in SAMPLE.glob('*.csv') if p.name!='alternative.csv'}
        body=dict(as_of=as_of,files={n:base64.b64encode(v).decode() for n,v in raw.items()})
        result=tasks.enqueue(c,u,req.headers.get('Idempotency-Key',''),'preview',body)
    return result if req.url.path=='/api/tasks' else wait_result(req,result['id'],True)

@app.post('/api/batches/{bid}/publish')
def publish(req:Request,bid:int,body:dict):
    with connect() as c:
        u=identity(c,req)[0]
        note=body.get('note','')
        s.require(valid(note) and not set(body)-{'note'},'请核对修订说明',400)
        result=tasks.enqueue(c,u,req.headers.get('Idempotency-Key',''),'publish',dict(id=bid,note=note.strip()))
    return wait_result(req,result['id'])

@app.get('/api/tickets/{tid}/assist')
def assistant(req:Request,tid:int,mode:str='template'):
    with reads.reader() as c:
        u=identity(c,req)[0]
        t=s.tickets(c,u,tid)
        s.require(t['batch_state']=='active','历史工单只读')
        s.require(mode in advice.MODES,'不支持该模式',400)
        return dict(version=t['version'],sync=bridge.view(c,t),**advice.explain(c,u,t,mode))

@app.post('/api/tickets/{tid}/bridge/{action}')
def sheet(req:Request,tid:int,action:str,body:dict):
    with connect() as c:
        u=identity(c,req)[0]
        s.allow(u,'clerk','supervisor')
        s.require(action in ('push','check','note'),'操作不存在',404)
        fields={'version','note' if action=='note' else 'scenario'}
        s.require(set(body)==fields and valid(body.get('note',''),500) and
                  valid(body.get('scenario',''),24) and body.get('scenario','normal') in bridge.SCENARIOS,
                  '请核对模拟操作参数',400)
        locked=c.execute('SELECT id FROM jobs WHERE tenant=%s AND shop=%s AND id=%s FOR UPDATE',
                         (*s.scope(u),tid)).fetchone()
        s.require(locked,'未找到工单',404)
        t=s.tickets(c,u,tid)
        return mutate(c,req,u,body,lambda:bridge.change(c,u,t,action,body))

@app.post('/api/tickets/{tid}/{op}')
def act(req:Request,tid:int,op:str,body:dict):
    with connect() as c:
        u=identity(c,req)[0]
        fields={'approve':{'receipt'},'apply':{'credit'},'reverse':{'allocation_id'}}
        s.require(not set(body)-{'note','version'}-fields.get(op,set()) and valid(body.get('note',''))
                  and all(valid(body.get(k,''),256) for k in ('credit','receipt'))
                  and type(body.get('allocation_id',0)) is int,'请核对操作字段，金额由系统计算',400)
        return mutate(c,req,u,body,lambda:s.change(c,u,tid,op,body))

if __name__=='__main__':
    import threading, subprocess, sys
    server=uvicorn.Server(uvicorn.Config(app,host='127.0.0.1',port=PORT,access_log=False,proxy_headers=False))
    def watch():
        flag=HOME/('stop-'+os.environ['HS_LAUNCH'])
        while not server.should_exit:
            if flag.exists():
                flag.unlink()
                server.should_exit=True
                break
            threading.Event().wait(.35)
    threading.Thread(target=watch,daemon=True).start()
    stop=HOME/('stop-worker-'+os.environ['HS_LAUNCH'])
    def supervise():
        while not server.should_exit:
            with (HOME/'worker.log').open('ab') as log:
                p=subprocess.Popen([sys.executable,'-B','-m','haishu.web.tasks'],stdin=subprocess.PIPE,
                    stdout=log,stderr=log,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
                p.wait()
                p.stdin.close()
            if not server.should_exit:
                time.sleep(1)
    worker=threading.Thread(target=supervise,daemon=True)
    worker.start()
    try:
        server.run()
    finally:
        server.should_exit=True
        reads.close()
        stop.touch()
        worker.join(timeout=15)
