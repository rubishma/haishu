"""Loopback HTTP boundary. Each mutation and its idempotency record share one transaction."""
import os
import hashlib
import secrets
import hmac
from typing import List
from datetime import date
import psycopg
import uvicorn
from fastapi import FastAPI, Request, Response, Form, File, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from .db import ROOT, HERE, HOME, connect, password
from . import staging, service as s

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
        limit=9*1024*1024 if req.url.path=='/api/preview' else 16384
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
def desk(req:Request):
    with connect() as c:
        c.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
        return s.desk(c,identity(c,req)[0])

@app.get('/api/batches/{bid}')
def batch(req:Request,bid:int):
    with connect() as c:
        return s.public_batch(s.batch(c,identity(c,req)[0],bid))

@app.get('/api/tickets/{tid}')
def ticket(req:Request,tid:int):
    with connect() as c:
        c.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
        return s.detail(c,identity(c,req)[0],tid)

@app.get('/api/batches/{bid}/files/{name}')
def document(req:Request,bid:int,name:str):
    with connect() as c:
        u=identity(c,req)[0]
        s.require(name in staging.NAMES,'未找到原件',404)
        row=c.execute("""SELECT d.raw FROM documents d JOIN imports b ON b.id=d.batch_id
                     WHERE b.id=%s AND d.name=%s AND b.tenant=%s AND b.shop=%s""",
                     (bid,name,*s.scope(u))).fetchone()
        s.require(row,'未找到原件',404)
        return Response(row['raw'],media_type='application/octet-stream',
                        headers={'Content-Disposition':f'attachment; filename="{name}"'})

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
        signature={k:hashlib.sha256(v).hexdigest() for k,v in raw.items()}
        result=mutate(c,req,u,[as_of,signature],lambda:s.preview(c,u,raw,staging.stage(raw,as_of)))
        return s.public_batch(s.batch(c,u,result['id']))

@app.post('/api/batches/{bid}/publish')
def publish(req:Request,bid:int,body:dict):
    with connect() as c:
        u=identity(c,req)[0]
        note=body.get('note','')
        s.require(valid(note) and not set(body)-{'note'},'请核对修订说明',400)
        return mutate(c,req,u,body,lambda:s.publish(c,u,bid,note.strip()))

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
    import threading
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
    server.run()
