"""After quality_scope, on its stopped isolated cluster only. No persisted app data."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import json
import os
import socket
import subprocess
import sys
import tempfile
import time

from fastapi import HTTPException

if __name__=='__main__':
    os.environ['HS_INSTANCE']='qascope01'
from quality_density import AS_OF, ROOT, api, check, db, fixture
from haishu.web import large, reads, service, staging


def state(index):
    with reads.reader() as conn:
        row=conn.execute("""SELECT pg_backend_pid() AS pid,pg_postmaster_start_time() AS started,
                            current_setting('transaction_read_only') AS ro,
                            current_setting('transaction_isolation') AS level,current_user AS role""").fetchone()
        check((row['ro'],row['level'],row['role'])==('on','repeatable read','hs_app'),'unsafe reader')
        time.sleep(.02)
        return row['pid'],row['started']


def upgrade():
    with tempfile.TemporaryDirectory(dir=db.HOME) as tmp,db.connect() as c:
        u=c.execute("SELECT name,role,tenant,shop FROM members WHERE name='clerk'").fetchone()
        count=c.execute('SELECT count(*) n FROM imports').fetchone()['n']
        for n in (5,6):
            folder=Path(tmp)
            fixture(folder,n,2)
            files={p.name:p.read_bytes() for p in folder.glob('*.csv')}
            data=staging.stage(files,AS_OF)
            check(not data['blocked'],'stage')
            # Synthetic pending records mimicking the old version marker.
            data['version']='large-1.0.0' if n==6 else '2.0.0'
            data['large']=n==6
            bid=service.preview(c,u,{},data)['id']
            try:
                service.publish(c,u,bid,'')
                raise ValueError('obsolete preview accepted')
            except HTTPException as exc:
                check(exc.status_code==409 and '规则' in exc.detail,'unexpected failure')
            if n==6:
                api.meta={'as_of':AS_OF}
                spec=api.inventory(folder)
                first=large.begin(c,u,spec)['id']
                c.execute('UPDATE large_uploads SET batch_id=%s WHERE id=%s',(bid,first))
                fresh=large.begin(c,u,spec)['id']
                check(first!=fresh and large.begin(c,u,spec)['id']==fresh,'old signature reused')
        c.rollback()
        check(c.execute('SELECT count(*) n FROM imports').fetchone()['n']==count,'rollback')
        print('PASS old markers rejected, fresh upload stable, transaction rolled back',flush=True)


def main():
    name='qascope01'
    check(db.HOME==ROOT/'runs'/name and json.loads((db.HOME/'local.json').read_text())['port']==48496,
          'wrong cluster')
    for port in (48496,8896):
        with socket.socket() as sock:
            check(sock.connect_ex(('127.0.0.1',port))!=0,'QA instance in use')
    args=['--instance',name,'--pg-port','48496','--port','8896']
    def cli(action):
        subprocess.run([sys.executable,'-B','local_web.py',action,*args],check=True,cwd=ROOT,timeout=60)
    cli('db')
    try:
        upgrade()
        with ThreadPoolExecutor(max_workers=12) as pool:
            before=set(pool.map(state,range(20)))
            check(1<=len(before)<=4,'pool capacity')
            cli('stop-db')
            cli('db')
            after=set(pool.map(state,range(20)))
            check(1<=len(after)<=4 and min(x[1] for x in after)>max(x[1] for x in before),'restart')
        print('PASS 20+20 reads, backend counts before/after',len(before),len(after))
    finally:
        reads.close()
        cli('stop-db')


if __name__=='__main__':
    main()
