"""Run against an isolated qasize instance only. Log every stage before advancing."""
import csv
import hashlib
import http.client
import io
import json
import re
import shutil
import subprocess
import sys
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

from benchmark6 import ROOT, sample, db
from http_accept import Client, check
from scale_data import generate
from scale_checks import verify
from haishu.web import service

BLOCK = 1048576
clock = time.perf_counter


def log(event, **fields):
    rec = dict(utc=datetime.now(timezone.utc).isoformat(), event=event, n=n,
               free_mib=sample()[2], **fields)
    with report.open('a', encoding='utf8') as f:
        print(json.dumps(rec, ensure_ascii=False), file=f)
    print(event, n, fields.get('ms', ''), flush=True)


def elapsed(t):
    return round((clock()-t)*1000, 3)


def watch():
    while not done.wait(.5):
        floor[0] = min(floor[0], sample()[2])


def user(name='clerk'):
    return Client(port).login(name, json.loads((home/'accounts.json').read_text())[name])


def request(path, body=None, expected=200, key=None, download=False):
    headers = {'Origin':f'http://127.0.0.1:{port}', 'X-CSRF':cl.csrf,
               'Cookie':'; '.join(f'{k}={v}' for k,v in cl.cookies.items()),
               'Idempotency-Key':key or str(uuid.uuid4())}
    if isinstance(body, bytes):
        headers['Content-Type']='application/octet-stream'
    elif body is not None:
        headers['Content-Type']='application/json'
        body=json.dumps(body).encode()
    conn=http.client.HTTPConnection('127.0.0.1',port,timeout=1200)
    try:
        conn.request('GET' if body is None else 'POST',path,body,headers)
        r=conn.getresponse()
        if r.status!=expected:
            raise AssertionError((path,r.status,r.read(350)))
        if download:
            h=hashlib.sha256()
            for data in iter(lambda:r.read(BLOCK),b''):
                h.update(data)
            return h.hexdigest()
        if path.endswith('/export') and expected==200:
            total=count=0
            with io.TextIOWrapper(r,encoding='utf-8-sig',newline='') as f:
                for row in csv.DictReader(f):
                    count+=1
                    check(row['line']==f'L{count:07}' and row['invoice']==meta['invoice']
                          and row['currency']=='USD' and row['shop']=='S1','wrong export row')
                    total+=int(row['amount_cents'])
            check(count==n and total==meta['raw_cents'],'export control')
            return count
        return json.loads(r.read())
    finally:
        conn.close()


def inventory(folder):
    files={}
    for p in sorted(folder.glob('*.csv')):
        with p.open('rb') as f:
            files[p.name]=dict(bytes=p.stat().st_size,parts=[
                hashlib.sha256(b).hexdigest() for b in iter(lambda:f.read(BLOCK),b'')])
    return dict(as_of=meta['as_of'], files=files)


def send(folder, spec, endpoint):
    received=cl.get(endpoint)['received']
    parts=0
    for name,f in reversed(list(spec['files'].items())):
        with (folder/name).open('rb') as src:
            for i in reversed(range(len(f['parts']))):
                if i not in received[name]:
                    src.seek(i*BLOCK)
                    result=request(f'{endpoint}/parts/{name}/{i}',src.read(BLOCK))
                    check(result['digest']==f['parts'][i],'part hash')
                    parts+=1
    return parts


def state(bid):
    with db.connect(False,home) as c:
        r=c.execute("""SELECT status,(SELECT count(*) FROM jobs WHERE batch_id=i.id) jobs,
            (SELECT count(*) FROM audit WHERE batch_id=i.id AND action='create') opened,
            (SELECT count(*) FROM audit WHERE batch_id=i.id AND action='publish') releases
            FROM imports i WHERE id=%s""",(bid,)).fetchone()
        return r


def faults(folder,spec,endpoint):
    global cl
    path=endpoint+'/parts/invoice.csv/1'
    with (folder/'invoice.csv').open('rb') as src:
        src.seek(BLOCK)
        part=src.read(BLOCK)
    check(part,'need second segment')
    request(path, b'X'+part[1:],422)
    request(path, b'x'*(BLOCK+1),413)
    key=str(uuid.uuid4())
    request(path,part,key=key)
    request(path,part,key=key)
    request(path,part)
    request(path,b'0',409,key=key)
    request(endpoint+'/finish',{},409)
    for account,code in [('clerk2',404),('other',404),('auditor',403),('manager',404)]:
        user(account).request(endpoint,allowed=[code])
    Client(port).request(endpoint,allowed=[401])
    cl.request(endpoint+'/finish',{},omit_csrf=True,allowed=[403])
    check(cl.get(endpoint)['received']['invoice.csv']==[1],'duplicate part persisted')
    log('rejections',bad=422,oversized=413,changed_key=409,incomplete=409,identity=[404,404,403,404,401,403])
    for action in ('stop','start'):
        subprocess.run([sys.executable,'-B','local_web.py',action,'--instance',instance,
                        '--port',str(port),'--pg-port',str(pg)],cwd=ROOT,check=True,timeout=90)
    cl=user()
    uid=cl.post('/api/large',spec)['id']
    status=cl.get(endpoint)
    check(endpoint==f'/api/large/{uid}' and status['received']['invoice.csv']==[1]
          and status['batch_id'] is None,'resume state')
    log('restart',uid=uid,received=status['received'])
    bad=folder.parent/'bad'
    shutil.copytree(folder,bad)
    p=bad/'invoice.csv'
    lines=p.read_bytes().splitlines(keepends=True)
    lines[-1]=lines[1].split(b',')[0]+b','+lines[-1].split(b',',1)[1].replace(
        f'L{n:07}'.encode(),b'L0000001',1)
    p.write_bytes(b''.join(lines))
    wrong=inventory(bad)
    broken='/api/large/'+str(cl.post('/api/large',wrong)['id'])
    send(bad,wrong,broken)
    result=request(broken+'/finish',{},422)
    with db.connect(False,home) as c:
        check(not c.execute('SELECT id FROM imports WHERE invoice=%s',(meta['invoice'],)).fetchone(),'bad batch')
    log('duplicate_line',http=422,detail=result['detail'])


def trial():
    global meta,cl
    before=sample()
    disk=shutil.disk_usage(ROOT).free//BLOCK
    check(before[2]>1500 and disk>6144, 'resource guard')
    t=clock()
    folder=report.parent/'csv'
    if folder.exists():
        meta=json.loads((report.parent/'meta.json').read_text())
        check(meta['n']==n and meta['seed']==61227, 'fixture mismatch')
    else:
        folder.mkdir()
        meta=generate(folder,n,61227)
        (report.parent/'meta.json').write_text(json.dumps(meta))
    log('generate',ms=elapsed(t),disk_mib=disk,meta=meta)
    cl=user()
    t=clock()
    spec=inventory(folder)
    uid=cl.post('/api/large',spec)['id']
    endpoint=f'/api/large/{uid}'
    log('manifest',uid=uid,ms=elapsed(t),parts=sum(len(v['parts']) for v in spec['files'].values()))
    if n==20001 and not (folder.parent/'bad').exists():
        faults(folder,spec,endpoint)
    t=clock()
    count=send(folder,spec,endpoint)
    log('upload',ms=elapsed(t),sent=count)
    t=clock()
    bid=request(endpoint+'/finish',{})['id']
    log('finish',ms=elapsed(t),bid=bid)
    batch=f'/api/batches/{bid}'
    pending=dict(status='preview',jobs=0,opened=0,releases=0)
    key='scale-release-'+str(uid)
    if state(bid)==pending:
        request(batch+'/export',expected=409)
        if n==20001:
            with db.connect(False,home) as c:
                u=c.execute("SELECT name,role,tenant,shop FROM members WHERE name='clerk'").fetchone()
                service.publish(c,u,bid,'')
                staged=c.execute('SELECT count(*) n FROM jobs WHERE batch_id=%s',(bid,)).fetchone()['n']
                check(staged==meta['tickets'] and state(bid)==pending,'half visible')
                c.rollback()
            check(state(bid)==pending,'rollback')
            log('rollback',written=staged,external=state(bid))
        t=clock()
        check(request(batch+'/publish',{},key=key)['id']==bid,'publish id')
        log('publish',ms=elapsed(t),bid=bid)
    t=clock()
    same=cl.post('/api/large',spec)['id']
    check(same==uid and cl.get(endpoint)['batch_id']==bid and request(endpoint+'/finish',{})['id']==bid
          and request(batch+'/publish',{},key=key)['id']==bid,'replay id')
    log('replay',ms=elapsed(t),bid=bid)
    visible=state(bid)
    check(visible==dict(status='active',jobs=meta['tickets'],opened=meta['tickets'],releases=1),'publication')
    user('clerk2').request(batch+'/files/invoice.csv',allowed=[404])
    t=clock()
    for name,sha in meta['files'].items():
        check(request(batch+'/files/'+name,download=True)==sha,'download '+name)
    log('originals',ms=elapsed(t),checked=6)
    t=clock()
    rows=request(batch+'/export')
    log('export',ms=elapsed(t),rows=rows)
    t=clock()
    with db.connect(False,home) as c:
        r=c.execute("SELECT payload,pg_column_size(payload) sz FROM imports WHERE id=%s",(bid,)).fetchone()
        jobs=[x['spec'] for x in c.execute("SELECT spec FROM jobs WHERE batch_id=%s",(bid,))]
        size=c.execute('SELECT pg_database_size(current_database()) bytes').fetchone()['bytes']
    truth=verify(folder,r['payload'],jobs)
    log('oracle',ms=elapsed(t),truth=truth,db_bytes=size,payload_db_bytes=r['sz'],**visible)
    after=sample()
    log('complete',low_mib=floor[0],host_cpu_pct=round(100*(1-(after[0]-before[0])/(after[1]-before[1])),2))


if __name__=='__main__':
    instance,web,dbport,rows,dest=sys.argv[1:]
    port,pg,n=int(web),int(dbport),int(rows)
    check(re.fullmatch(r'qasize[a-z0-9]+',instance) and 1<=n<=1000000,'test instance only')
    home=ROOT/'runs'/instance
    check(Client(port).get('/health')['instance']==instance and
          json.loads((home/'local.json').read_text())['port']==pg,'wrong instance')
    report=Path(dest)/str(n)/'raw.jsonl'
    report.parent.mkdir(parents=True,exist_ok=True)
    floor=[sample()[2]]
    done=threading.Event()
    threading.Thread(target=watch,daemon=True).start()
    try:
        trial()
    except Exception as error:
        log('failure',reason=str(error)[:450])
        raise
    finally:
        done.set()
