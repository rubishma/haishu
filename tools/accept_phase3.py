"""One repeatable suite on an independent synthetic cluster. Never resets any existing database."""
import os
from pathlib import Path
import secrets
import subprocess
import sys
import argparse

ROOT=Path(__file__).resolve().parents[1]

def run(exe,*args):
    subprocess.run([str(exe),'-X','utf8','-B',*map(str,args)],check=True,cwd=ROOT)

if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--port',type=int,default=8741)
    parser.add_argument('--pg-port',type=int,default=55447)
    args=parser.parse_args()
    name='qa'+secrets.token_hex(5)
    home=ROOT/'runs'/name
    if home.exists():
        sys.exit('Use a fresh instance')
    os.environ['HS_INSTANCE']=name
    py=sys.executable
    vp=ROOT/'work'/'phase3'/'venv'/'Scripts'/'python.exe'
    run(py,'-m','unittest','discover','-s','tests','-q')
    run(py,'tools/accept_phase2.py')
    run(py,'-m','unittest','qa.test_staging','-q')
    def service(action):
        run(py,'local_web.py',action,'--instance',name,'--port',args.port,'--pg-port',args.pg_port)
    def test(*opts):
        run(py,'qa/http_accept.py',f'http://127.0.0.1:{args.port}',home/'accounts.json',*opts)
    try:
        service('start')
        run(vp,'-m','pip','check')
        test()
        test('--self-review')
        run(vp,'qa/revisions.py',args.port)
        service('stop')
        service('start')
        test('--verify-only')
    finally:
        if (home/'local.json').exists():
            service('stop')
    print('PASS all synthetic phase 3 checks; isolated instance retained:',name)
