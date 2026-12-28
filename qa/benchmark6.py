"""Windows loopback benchmark. Run with the existing project venv, never on an existing database."""
import argparse,concurrent.futures,ctypes,hashlib,json,math,os,platform,random,secrets,shutil
import subprocess,sys,threading,time
from datetime import datetime,timezone
from pathlib import Path
from http_accept import Client,check
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from haishu.web import db
from haishu.web.app import SAMPLE

SEED=61227
clock=time.perf_counter
def ms(t):
    return round((clock()-t)*1000,3)

def inputs(i):
    rng=random.Random(SEED+i)
    invoice=f'LOAD{i:02}'
    sheets={k:[(SAMPLE/(k+'.csv')).read_text(encoding='utf-8-sig').splitlines()[0]]
            for k in ('orders','parcels','items','invoice','controls','rates')}
    sheets['rates'].append('C1,STD,V1,2026-11-01,2026-12-01,USD,6.00,2.00,CT1')
    remote=set(rng.sample(range(8000),2000))
    changes=rng.sample(range(8000),160)
    delta={j:(1 if k<80 else -1) for k,j in enumerate(changes)}
    for j in range(6000):
        sheets['orders'].append(f'S1,O{i}{j:05},L,SKU{j%50},{2 if j<2000 else 1},0,2026-11-25T21:00:00-08:00')
    for j in range(8000):
        p=f'P{i}{j:05}'
        t=f'T{i}{j:05}'
        sheets['items'].append(f'S1,O{i}{j%6000:05},L,W1,{p},1,SALE')
        sheets['parcels'].append(f'W1,{p},C1,{t},2026-11-{10+j%12}T11:00:00-08:00,{int(j in remote)},Z{j},STD')
        for fee,value in [('BASE',6+delta.get(j,0))]+([('REMOTE',2)] if j in remote else []):
            num=len(sheets['invoice'])
            sheets['invoice'].append(f'AC1,{invoice},L{num:05},{p},{t},{fee},{value}.00,USD,2026-11-26')
    sheets['controls'].append(f'AC1,{invoice},10000,52000.00,USD,COMPLETE,2026-11-26')
    return {k+'.csv':'\n'.join(v)+'\n' for k,v in sheets.items()}

def sample():
    kernel=ctypes.windll.kernel32
    idle,syscpu,user=[ctypes.c_ulonglong() for _ in range(3)]
    if not kernel.GetSystemTimes(ctypes.byref(idle),ctypes.byref(syscpu),ctypes.byref(user)):
        raise OSError('GetSystemTimes')
    mem=(ctypes.c_ulonglong*8)()
    mem[0]=64
    if not kernel.GlobalMemoryStatusEx(ctypes.byref(mem)):
        raise OSError('GlobalMemoryStatusEx')
    return (idle.value,syscpu.value+user.value,mem[2]//1048576)

def log(phase,**kw):
    row=dict(utc=datetime.now(timezone.utc).isoformat(),round=round_id,phase=phase,**kw)
    with (out/'raw.jsonl').open('a',encoding='utf8') as f:
        f.write(json.dumps(row,ensure_ascii=False)+'\n')
        f.flush()
        os.fsync(f.fileno())
    print(round_id,phase,str(kw)[:130],flush=True)

def service(action):
    t=clock()
    subprocess.run(['python','-X','utf8','-B','local_web.py',action,'--instance',instance,
                    '--port',str(port),'--pg-port',str(pg)],check=True,cwd=ROOT,stdout=subprocess.DEVNULL)
    log(action,ms=ms(t))

def prepare():
    pw=json.loads((home/'accounts.json').read_text())
    with db.connect(True,home) as c:
        if round_id==1:
            for i in range(10):
                c.execute("""INSERT INTO members SELECT %s,tenant,shop,role,password_hash FROM members
                             WHERE name='clerk'""",('bench'+str(i),))
        before=c.execute("SELECT pg_database_size(current_database()) n").fetchone()['n']
    main=Client(port).login('clerk',pw['clerk'])
    check(main.get('/health')['instance']==instance,'wrong database')
    return main,pw['clerk'],before

def receive(user,files):
    job=user.post('/api/tasks',dict(as_of='2026-12-18'),form=True,files=files)
    start=clock()
    while clock()-start<90:
        r=user.get('/api/tasks/'+str(job['id']))
        if r['status']=='done':
            return r
        if r['status']=='failed':
            log('worker_failure',attempts=r['attempts'],error=r['last_error'])
            raise RuntimeError('worker failed')
        time.sleep(.2)
    raise TimeoutError('polling')

def trial(i):
    raw=inputs(i)
    manifest={k:hashlib.sha256(v.encode()).hexdigest() for k,v in raw.items()}
    log('input',seed=SEED+i,files=manifest,bytes=sum(len(v.encode()) for v in raw.values()))
    u,pw,size=prepare()
    idle,start,ram=sample()
    t=clock()
    job=receive(u,raw)
    pre=ms(t)
    bid=job['batch_id']
    path='/api/batches/'+str(bid)
    a=clock()
    preview=u.get(path)
    read=ms(a)
    check(not preview['blocked'],'preview blocked')
    a=clock()
    u.post(path+'/publish',{})
    total=ms(t)
    pub=ms(a)
    idle2,stop,ram2=sample()
    summary=preview['summary']
    log('import',total_ms=total,preview_ms=pre,batch_ms=read,publish_ms=pub,attempts=job['attempts'],
        host_cpu_pct=round(100*(1-(idle2-idle)/(stop-start)),2),free_mib=[ram,ram2],batch=bid)
    check((summary['raw_cents'],summary['due_cents'])==(5200000,5200000),'money')
    check(len(preview['results']['charges'])==10000 and len(preview['results']['fulfillment'])==6000,'count')
    actual=[x['delta_cents'] for x in preview['results']['findings']]
    check(actual.count(100)==actual.count(-100)==80,'direction')
    del preview
    t=clock()
    again=receive(u,raw)
    replay=ms(t)
    check(again['batch_id']==bid,'duplicate')
    with db.connect(False,home) as c:
        data=c.execute('SELECT id,version,spec FROM jobs WHERE batch_id=%s ORDER BY id',(bid,)).fetchall()
        r=c.execute("""SELECT count(*) FILTER(WHERE action='publish') pub,
                       count(*) FILTER(WHERE action='create') jobs FROM audit WHERE batch_id=%s""",(bid,)).fetchone()
        check(len(data)==160 and r==dict(pub=1,jobs=160),'published twice')
        size2=c.execute('SELECT pg_database_size(current_database()) n').fetchone()['n']
        log('replay',ms=replay,db_growth=size2-size,raw=5200000,due=5200000,excess=80,short=80,**r)
    for label,path in [('desk','/api/desk'),('assist','/api/tickets/'+str(data[0]['id'])+'/assist')]:
        a=clock()
        response=u.get(path)
        log(label,ms=ms(a))
    with concurrent.futures.ThreadPoolExecutor(10) as pool:
        clients=list(pool.map(lambda k:Client(port).login('bench'+str(k),pw),range(10)))
        for action in ('detail','distinct','compete'):
            gate=threading.Barrier(10)
            def call(k):
                r=data[20 if action=='compete' else k]
                url='/api/tickets/'+str(r['id'])
                client=clients[k]
                gate.wait(timeout=15)
                start=clock()
                try:
                    if action=='detail':
                        code,reply=client.request(url,allowed=range(200,600))
                        ok=code==200 and reply['ticket']['id']==r['id'] and reply['ticket']['code']==r['spec']['code']
                    else:
                        code,reply=client.request(url+'/claim',{'version':r['version']},allowed=range(200,600))
                        ok=code==200 and reply['id']==r['id']
                    return dict(index=k,ms=ms(start),code=code,ok=ok)
                except Exception as e:
                    return dict(index=k,ms=ms(start),code=0,ok=False,error=type(e).__name__)
            results=list(pool.map(call,range(10)))
            log(action,requests=results)
    with db.connect(False,home) as c:
        state=c.execute("""SELECT count(*) FILTER(WHERE j.status='claimed') claimed,
           (SELECT count(*) FROM audit WHERE batch_id=%s AND action='claim') events
           FROM jobs j WHERE batch_id=%s""",(bid,bid)).fetchone()
        log('check',**state)
    with db.connect(False,home) as c:
        for label,columns in [('whole','payload'),('slice',"payload->'candidates'")]:
            a=clock()
            core=c.execute('SELECT '+columns+' AS chunk FROM imports WHERE id=%s',(bid,))
            fetch=ms(a)
            a=clock()
            payload=core.fetchone()['chunk']
            parse=ms(a)
            log('probe',projection=label,fetch_ms=fetch,decode_ms=parse,
                size=len(json.dumps(payload,ensure_ascii=False).encode()))
            del payload

if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('label',choices=['before','after','repeat'])
    parser.add_argument('--port',type=int,default=8851)
    parser.add_argument('--pg',type=int,default=55551)
    args=parser.parse_args()
    instance='qap'+secrets.token_hex(4)
    home=ROOT/'runs'/instance
    out=ROOT/'work'/'phase6'/instance
    out.mkdir(parents=True,exist_ok=False)
    port,pg=args.port,args.pg
    round_id=0
    check(not home.exists(),'fresh instance required')
    print(instance,flush=True)
    log('setup',instance=instance,port=port,pg=pg,label=args.label,python=sys.version.split()[0],
        os=platform.platform(),logical=os.cpu_count(),free_bytes=shutil.disk_usage(ROOT).free,
        benchmark=hashlib.sha256(Path(__file__).read_bytes()).hexdigest())
    for round_id in range(1,6):
        try:
            service('start')
            trial(round_id)
        except Exception as e:
            log('failure',error=type(e).__name__,description=str(e)[:110])
            raise
        finally:
            if (home/'local.json').exists():
                service('stop')
    log('complete')
