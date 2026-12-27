"""Synthetic high-exception test, one complete parcel per order, opposite 1-cent errors."""
import hashlib
import http.client
import json
import re
import shutil
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path
from statistics import median

import scale_run as api
from scale_data import HEADERS
from http_accept import Client, check
from benchmark6 import ROOT, db, sample

SEED=61228
AS_OF='2026-12-18'
clock=time.perf_counter


def fixture(folder,n,bad,amount='6.00'):
    import random
    inv=f'D{n}X{bad}'
    ids=random.Random(SEED).sample(range(n),bad)
    delta={index:1 if i%2==0 else -1 for i,index in enumerate(ids)}
    text={k:[v] for k,v in HEADERS.items()}
    text['rates'].append(f'C1,STD,V1,2026-11-01,2026-12-01,USD,{amount},2.00,CT1')
    text['controls'].append(f'AC1,{inv},{n},{n*6}.{bad%2:02},USD,COMPLETE,2026-11-26')
    for i in range(n):
        text['orders'].append(f'S1,O{i},L,S,1,0,2026-11-25T21:00:00-08:00')
        text['items'].append(f'S1,O{i},L,W1,P{i},1,SALE')
        text['parcels'].append(f'W1,P{i},C1,T{i},2026-11-15T11:00:00-08:00,0,Z{i},STD')
        fee={1:'6.01',-1:'5.99',0:'6.00'}[delta.get(i,0)]
        text['invoice'].append(f'AC1,{inv},L{i},P{i},T{i},BASE,{fee},USD,2026-11-26')
    for k,values in text.items():
        (folder/(k+'.csv')).write_bytes(('\n'.join(values)+'\n').encode())
    return inv,delta


def measure(path):
    conn=http.client.HTTPConnection('127.0.0.1',api.port,timeout=90)
    try:
        t=clock()
        conn.request('GET',path,headers={'Cookie':'; '.join(f'{k}={v}' for k,v in api.cl.cookies.items())})
        r=conn.getresponse()
        check(r.status==200,'GET '+path+' '+str(r.status))
        size=0
        while True:
            b=r.read(1024*256)
            if not b:
                break
            size+=len(b)
        return dict(ms=api.elapsed(t),bytes=size)
    finally:
        conn.close()


def inspect_web_limit(root):
    from haishu.web.staging import stage
    for n in (90,91):
        with tempfile.TemporaryDirectory(dir=root) as name:
            folder=Path(name)
            fixture(folder,n,0,'999999999999.99')
            data=stage({p.name:p.read_bytes() for p in folder.glob('*.csv')},AS_OF)
            expected=n*99999999999999
            value=data['summary'].get('due_cents')
            print(json.dumps(dict(n=n,expected=expected,preview=value,
                  browser=int(float(value)) if value is not None else None,blocked=data['blocked'],
                  codes=[i['code'] for i in data['issues']])))
            check((n==90 and not data['blocked'] and value==expected) or
                  (n==91 and data['blocked'] and value is None and not data['tickets']),'unsafe web amount')


def run(instance,port,out):
    check(re.fullmatch(r'qadense[0-9]+',instance) and Client(port).get('/health')['instance']==instance,'test only')
    api.home=ROOT/'runs'/instance
    api.port=port
    api.cl=api.user()
    api.meta={'as_of':AS_OF}
    def log(event,**kw):
        row=dict(utc=datetime.now(timezone.utc).isoformat(),event=event,free_mib=sample()[2],**kw)
        with out.open('a',encoding='utf8') as f:
            print(json.dumps(row,ensure_ascii=False),file=f)
        print(event,kw.get('n',''),kw.get('ms',''),flush=True)
    check(not out.exists() and not api.cl.get('/api/history')['batches'],'fresh DB and log required')
    log('setup',instance=instance,seed=SEED)
    fresh=[]
    for _ in range(12):
        t=clock()
        with db.connect(False,api.home) as c:
            connect_ms=api.elapsed(t)
            t=clock()
            c.execute('SELECT 1').fetchone()
            fresh.append([connect_ms,api.elapsed(t)])
    log('db',pairs=fresh,connect_ms=median(r[0] for r in fresh),query_ms=median(r[1] for r in fresh))
    for n,bad in [(10000,1000),(10000,5000),(10000,10000),(20000,20000),(20001,20001)]:
        check(sample()[2]>1536 and shutil.disk_usage(ROOT).free>6144*1048576,'resource guard')
        with tempfile.TemporaryDirectory(dir=out.parent) as name:
            folder=Path(name)
            inv,expected=fixture(folder,n,bad)
            t=clock()
            spec=api.inventory(folder)
            endpoint='/api/large/'+str(api.cl.post('/api/large',spec)['id'])
            sent=api.send(folder,spec,endpoint)
            log('uploaded',n=n,bad=bad,ms=api.elapsed(t),parts=sent,
                input_hash=hashlib.sha256(json.dumps(spec,sort_keys=True).encode()).hexdigest())
            t=clock()
            if bad>20000:
                err=api.request(endpoint+'/finish',{},422)
                with db.connect(False,api.home) as c:
                    check('20000' in err['detail'] and not c.execute(
                      'SELECT id FROM imports WHERE invoice=%s UNION ALL SELECT id FROM jobs WHERE invoice=%s',
                      (inv,inv)).fetchone(),'over-limit evidence or partial batch')
                log('refused',n=n,ms=api.elapsed(t),detail=err['detail'],http=422)
                continue
            bid=api.request(endpoint+'/finish',{})['id']
            pre=api.elapsed(t)
            check(api.state(bid)==dict(status='preview',jobs=0,opened=0,releases=0),'half batch')
            route='/api/batches/'+str(bid)
            t=clock()
            published=api.request(route+'/publish',{},key='density-'+inv)
            pub=api.elapsed(t)
            check(published['id']==bid and api.request(endpoint+'/finish',{})['id']==bid,'batch id')
            check(api.state(bid)==dict(status='active',jobs=bad,opened=bad,releases=1),'duplicate publication')
            with db.connect(False,api.home) as c:
                brief=c.execute('SELECT summary FROM import_briefs WHERE batch_id=%s',(bid,)).fetchone()['summary']
                check([brief[k] for k in ('raw_cents','due_cents','excess_cents','short_cents')]==
                      [n*600,n*600,bad//2,bad//2],'summary')
                tid=None
                for r in c.execute('SELECT id,spec FROM jobs WHERE batch_id=%s ORDER BY id',(bid,)):
                    tid=tid or r['id']
                    j=r['spec']
                    i=int(j['lines'][0][1:])
                    d=expected.pop(i)
                    check((j['code'],j['cap_cents'],j['parcel'],j['orders'],j['source_rows'])==
                         ('EXCESS' if d>0 else 'SHORT',max(0,d),f'P{i}',[f'O{i}'],[i+2]),'job mismatch')
                check(not expected,'missing jobs')
            log('published',n=n,bad=bad,preview_ms=pre,publish_ms=pub,summary=brief,verified=bad,bid=bid)
            calls={'desk':'/api/desk','brief':'/api/history?limit=2','detail':f'/api/tickets/{tid}',
                   'evidence':route+'?ticket='+str(tid),'assist':f'/api/tickets/{tid}/assist'}
            for key,path in calls.items():
                rows=[measure(path) for _ in range(3)]
                log(key,n=n,bad=bad,ms=median(r['ms'] for r in rows),samples=rows)
            view=api.request(calls['evidence'])
            check(len(view['results']['findings'])==len(view['tables']['invoice'])==1,'evidence projection')
            check(view['results']['findings'][0]['parcel']==view['evidence_parcel'],'foreign evidence')
    api.cl.post('/api/logout',{})
    log('complete')


if __name__=='__main__':
    if sys.argv[1]=='money':
        inspect_web_limit(Path(sys.argv[2]))
    else:
        run(sys.argv[1],int(sys.argv[2]),Path(sys.argv[3]))
