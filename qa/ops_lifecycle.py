"""Disposable CLI/loopback acceptance only. Expect failing assertions on quality-r2-local."""
import json
from pathlib import Path
import socket
import subprocess
import sys
import time
from http_accept import Client, check

ROOT=Path(__file__).resolve().parents[1]
NAME='qaopsboot'
HOME=ROOT/'runs'/NAME
WEB,PG=8891,48491


def log(event,**values):
    print(json.dumps(dict(event=event,**values),ensure_ascii=False),flush=True)


def cli(action,web=WEB,pg=PG,required=True):
    result=subprocess.run([sys.executable,'-B','local_web.py',action,'--instance',NAME,
        '--port',str(web),'--pg-port',str(pg)],cwd=ROOT,capture_output=True,timeout=90)
    line=(result.stderr or result.stdout).decode('utf8','replace').splitlines()
    log('cli',action=action,web=web,pg=pg,rc=result.returncode,
        diagnostic=(line[-1][:200] if line and result.returncode else ''))
    if required:
        check(result.returncode==0,'CLI '+action)
    return result.returncode


def opened(port):
    with socket.socket() as s:
        s.settimeout(.5)
        return s.connect_ex(('127.0.0.1',port))==0


def ops():
    r=subprocess.run([sys.executable,'-B','tools/ops4.py',NAME],cwd=ROOT,capture_output=True,timeout=20)
    answer=json.loads(r.stdout)
    log('ops',rc=r.returncode,**{k:v for k,v in answer.items() if k!='shops'})
    return r.returncode,answer


def run():
    check(not HOME.exists() and not any(map(opened,[WEB,PG,8898,48498])),'fresh isolated ports')
    checks={}
    try:
        cli('init')
        cli('start')
        cl=Client(WEB)
        check(cl.get('/health')['instance']==NAME,'wrong identity')
        cl.login('clerk',json.loads((HOME/'accounts.json').read_bytes())['clerk'])
        cl.get('/api/desk')
        checks['wrong_pg_start']=cli('start',pg=48498,required=False)!=0
        rc=cli('stop',web=8898,required=False)
        checks['wrong_stop']=rc!=0 and opened(WEB) and opened(PG)
        if not opened(WEB):
            cli('start')
        check(cl.get('/health')['instance']==NAME,'wrong identity')
        for _ in range(20):
            if ops()[0]==0:
                break
            time.sleep(.4)
        cli('stop-db')
        check(not opened(PG),'DB stop')
        rc,state=ops()
        liveness=cl.get('/health')['instance']==NAME
        code,_=cl.request('/ready',allowed=[404,503])
        api,_=cl.request('/api/desk/page',allowed=[503])
        log('outage',http=liveness,ready=code,desk=api)
        checks['degraded']=liveness and rc==2 and state.get('http') and state.get('database') is False and code==503
        checks['false_start']=cli('start',required=False)!=0
        cli('db')
        for _ in range(25):
            code,_=cl.request('/ready',allowed=[200,404,503])
            if code!=503:
                break
            time.sleep(.4)
        check(cl.get('/api/desk/page')['total']==0,'pooled reads')
        checks['recovered']=code==200 and ops()[0]==0
        cl.post('/api/logout',{})
        cli('stop')
        keys=HOME/'accounts.json'
        guide=HOME/'登录说明.txt'
        original=keys.read_bytes()
        note=guide.read_bytes()
        partial=json.loads(original)
        partial.pop('clerk')
        broken=json.dumps(partial).encode()
        try:
            keys.write_bytes(broken)
            rc=cli('start',required=False)
            changed=keys.read_bytes()!=broken
            checks['partial_file']=rc!=0 and not changed and guide.read_bytes()==note
            if rc==0:
                status,_=Client(WEB).request('/api/login',{'name':'clerk','password':json.loads(keys.read_bytes())['clerk']},
                                             allowed=[200,401])
                log('replacement_credential',http=status,changed=changed)
            cli('stop')
        finally:
            keys.write_bytes(original)
            guide.write_bytes(note)
        cli('start')
        Client(WEB).login('clerk',json.loads(original)['clerk'])
        log('restored_original',login=True)
    finally:
        cli('stop')
    log('checks',**checks)
    check(all(checks.values()) and not opened(WEB) and not opened(PG),'operational contract')


if __name__=='__main__':
    run()
