"""Wrong synthetic account file at rest. Never touch any running instance or print credentials."""
import json
import subprocess
import sys
from http_accept import Client,check
from ops_lifecycle import NAME, WEB, PG, HOME, opened

def invoke(action):
    r=subprocess.run([sys.executable,'-B','local_web.py',action,'--instance',NAME,
                      '--port',str(WEB),'--pg-port',str(PG)],capture_output=True,timeout=80)
    print(action,r.returncode,flush=True)
    return r

def test():
    check(NAME=='qaopsboot' and not opened(WEB) and not opened(PG),'isolated offline fixture only')
    keys=HOME/'accounts.json'
    guide=HOME/'登录说明.txt'
    original=keys.read_bytes()
    note=guide.read_bytes()
    check(json.loads(original)['clerk'] in note.decode('utf-8-sig'),'fixture')
    wrong=json.dumps(dict(json.loads(original),clerk='synthetic-wrong-copy')).encode()
    try:
        keys.write_bytes(wrong)
        result=invoke('start')
        preserved=guide.read_bytes()==note and keys.read_bytes()==wrong
        blocked=result.returncode!=0 and '凭据不匹配' in result.stderr.decode('utf8','replace')
        print('preserved',preserved,'blocked',blocked,flush=True)
        if result.returncode==0:
            code,_=Client(WEB).request('/api/login',{'name':'clerk','password':'synthetic-wrong-copy'},allowed=[200,401])
            print('guide login',code)
    finally:
        try:
            check(invoke('stop').returncode==0,'stop')
        finally:
            keys.write_bytes(original)
            guide.write_bytes(note)
    try:
        check(invoke('start').returncode==0,'original start')
        cl=Client(WEB).login('clerk',json.loads(original)['clerk'])
        cl.post('/api/logout',{})
        print('original login OK')
    finally:
        check(invoke('stop').returncode==0,'stop')
    check(preserved and blocked,'wrong local credentials accepted at bootstrap')

if __name__=='__main__':
    test()
