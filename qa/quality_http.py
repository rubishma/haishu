"""Loopback-only, after quality_scope. Temporarily detach one synthetic invoice part."""
from pathlib import Path
import json
import re
import subprocess
import sys
import tempfile

from quality_density import AS_OF, ROOT, Client, check, db, fixture


def run(name,port):
    home=ROOT/'runs'/name
    cl=Client(port)
    check(re.fullmatch('qascope[0-9]+',name) and cl.get('/health')['instance']==name,'isolated instance')
    cl.login('clerk',json.loads((home/'accounts.json').read_text())['clerk'])
    try:
        with db.connect(True,home) as c:
            row,=c.execute("""SELECT x.id,x.batch_id FROM large_uploads x JOIN imports i ON i.id=x.batch_id
                WHERE i.status='active' AND x.actor='clerk' AND i.invoice LIKE 'SC125-%'""").fetchall()
        batch='/api/batches/'+str(row['batch_id'])
        paths=[batch+'/files/invoice.csv',batch+'/export']
        before=[cl.request(p,raw=True)[1] for p in paths]
        check(all(before),'empty fixture')
        def rename(old,new):
            with db.connect(True,home) as c:
                check(c.execute('UPDATE large_parts SET name=%s WHERE upload_id=%s AND name=%s AND part=0',
                        (new,row['id'],old)).rowcount==1,'fixture not unique')
        rename('invoice.csv','held.csv')
        try:
            partial=[cl.request(p,allowed=[200,409],raw=True) for p in paths]
        finally:
            rename('held.csv','invoice.csv')
        check(before==[cl.request(p,raw=True)[1] for p in paths],'restore failed')
        codes=[s for s,_ in partial]
        print(json.dumps(dict(paths=paths,missing_http=codes,normal_bytes=list(map(len,before)),
                         missing_bytes=[len(b) for _,b in partial],restored=True)),flush=True)
        safe=True
        for n in (90,91):
            with tempfile.TemporaryDirectory(dir=home) as path:
                fixture(Path(path),n,0,'999999999999.99')
                files={f.name:f.read_text() for f in Path(path).glob('*.csv')}
            raw=cl.post('/api/preview',{'as_of':AS_OF},files=files,form=True,raw=True)
            obj=json.loads(raw)
            js=subprocess.check_output(['node','-e',
                "console.log(String(JSON.parse(require('fs').readFileSync(0,'utf8')).summary.due_cents))"],
                input=raw).decode().strip()
            expected=n*99999999999999
            codes_seen=[r['code'] for r in obj['issues']]
            print(json.dumps(dict(n=n,expected=expected,js=js,status=obj['status'],
                    tickets=len(obj['tickets']),issues=codes_seen)),flush=True)
            if n==90:
                check(js==str(expected) and obj['status']=='preview','valid precision')
            else:
                safe=(obj['status']=='blocked' and js=='undefined' and not obj['tickets'] and
                      'CENT_RANGE' in codes_seen)
                if safe:
                    cl.request('/api/batches/'+str(obj['id'])+'/publish',{},allowed=[409])
        check(safe and codes==[409,409],'unsafe amount or partial original')
    finally:
        cl.post('/api/logout',{})
        cl.request('/api/history',allowed=[401])


if __name__=='__main__':
    run(sys.argv[1],int(sys.argv[2]))
