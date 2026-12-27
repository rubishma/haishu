"""Offline local phase 4 acceptance. All writes confined to new synthetic instances."""
import argparse,os,secrets,subprocess,sys,time,json
from pathlib import Path
from contextlib import contextmanager

ROOT=Path(__file__).resolve().parents[1]
VP=ROOT/'work'/'phase3'/'venv'/'Scripts'/'python.exe'
PY=sys.executable
prefix=secrets.token_hex(4)
log=ROOT/'work'/'phase4'/prefix
log.mkdir(parents=True,exist_ok=False)
env=dict(os.environ,PYTHONUTF8='1',PYTHONUNBUFFERED='1',PYTHONDONTWRITEBYTECODE='1',PIP_NO_INDEX='1')
def event(**fields):
    with (log/'steps.jsonl').open('a',encoding='utf8') as f:
        f.write(json.dumps(dict(time=time.time(),**fields))+'\n')
def run(*cmd,instance=''):
    safe=[Path(str(x)).name if isinstance(x,Path) else str(x) for x in cmd]
    event(start=safe,instance=instance)
    with (log/'run.log').open('ab') as f:
        p=subprocess.Popen(list(map(str,cmd)),cwd=ROOT,env=dict(env,HS_INSTANCE=instance),
                           stdout=subprocess.PIPE,stderr=subprocess.STDOUT)
        for line in p.stdout:
            f.write(line)
            f.flush()
            print(line.decode('utf8','replace').strip()[:260],flush=True)
        status=p.wait()
    event(end=safe,code=status)
    if status:
        raise RuntimeError('Stopped at '+str(safe))
def service(name,i,action):
    run(PY,'-B','local_web.py',action,'--instance',name,'--port',8760+i,'--pg-port',55460+i)
@contextmanager
def cluster(code,i,mode):
    name='qa'+code+prefix
    h=ROOT/'runs'/name
    if h.exists():
        raise RuntimeError('Existing instance, refusing reuse')
    try:
        service(name,i,mode)
        yield name
    finally:
        if (h/'local.json').exists():
            service(name,i,'stop')
def http(name,i,*args):
    run(PY,'-B','qa/http_accept.py','http://127.0.0.1:'+str(8760+i),'runs/'+name+'/accounts.json',*args)

def main():
    opts=argparse.ArgumentParser()
    opts.add_argument('--edge',action='store_true')
    args=opts.parse_args()
    print('run',prefix,flush=True)
    run(PY,'-B','-m','unittest','discover','-s','tests','-q')
    run(PY,'-B','tools/accept_phase2.py')
    run(PY,'-B','-m','unittest','qa.test_staging','-q')
    run(VP,'-m','pip','check')
    with cluster('f',1,'init') as f:
        run(VP,'-B','qa/faults4.py',instance=f)
    with cluster('mold',2,'db') as a,cluster('mnew',3,'init') as b,cluster('mback',4,'db') as d:
        run(VP,'-B','qa/migration4.py',a,b,d)
    with cluster('s',5,'start') as src:
        http(src,5)
        http(src,5,'--self-review')
        run(VP,'-B','qa/revisions.py',8765,instance=src)
        run(PY,'-B','qa/matrix4.py',8765,'runs/'+src+'/accounts.json')
        if args.edge:
            run('node','qa/monitor4.cjs',src,8765)
        service(src,5,'stop')
        service(src,5,'start')
        http(src,5,'--verify-only')
        with cluster('r',6,'init') as dest:
            run(VP,'-B','qa/backup_checks.py',src,dest)
            service(dest,6,'start')
            http(dest,6,'--verify-only')
    print('PASS phase4 offline synthetic acceptance',prefix,flush=True)
    event(complete=True)

if __name__=='__main__':
    main()
