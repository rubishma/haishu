"""Controlled process exits on fresh synthetic instances only. No server fault endpoints."""
import os, sys, json, subprocess, time, base64
from datetime import datetime,timezone
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from haishu.web import tasks,service
from haishu.web.db import HOME,connect
from haishu.web.app import SAMPLE

def check(condition):
    if not condition:
        raise AssertionError('unexpected evidence')

def evidence(point,**data):
    row=dict(utc=datetime.now(timezone.utc).isoformat(),point=point,**data)
    print(json.dumps(row,ensure_ascii=False),flush=True)
    with (HOME/'faults.jsonl').open('a',encoding='utf8') as f:
        f.write(json.dumps(row,ensure_ascii=False)+'\n')
        f.flush()
        os.fsync(f.fileno())

def actor(c,name='clerk'):
    return c.execute('SELECT name,role,tenant,shop FROM members WHERE name=%s',(name,)).fetchone()

def submit(kind,payload,key):
    with connect() as c:
        return tasks.enqueue(c,actor(c),key,kind,payload)['id']

def snapshot(inv,tid):
    with connect() as c:
        row=c.execute("""SELECT count(*) batches,count(*) FILTER(WHERE status='active') active,
            max((payload->'summary'->>'raw_cents')::int) raw,max((payload->'summary'->>'due_cents')::int) due
            FROM imports WHERE invoice=%s""",(inv,)).fetchone()
        row.update(c.execute("""SELECT count(*) jobs,coalesce(sum((spec->>'cap_cents')::int),0) cap
             FROM jobs WHERE invoice=%s""",(inv,)).fetchone())
        row.update(c.execute("""SELECT count(*) publishes FROM audit a JOIN imports b ON b.id=a.batch_id
             WHERE b.invoice=%s AND a.action='publish'""",(inv,)).fetchone())
        row.update(c.execute('SELECT status,attempts,batch_id FROM tasks WHERE id=%s',(tid,)).fetchone())
        return row

def execute_fault(point,inv,tid):
    child=subprocess.run([sys.executable,'-B',__file__,point],cwd=ROOT,timeout=25)
    check(child.returncode==71)
    r=snapshot(inv,tid)
    evidence(point,exit=child.returncode,invoice=inv,**r)
    expected=int(point=='after_commit')
    check(r['active']==r['jobs']==r['publishes']==expected)
    check(r['batches']==int(point not in ('claim','read','calculated')))
    if expected:
        check(r['status']=='done' and not tasks.once())
    else:
        check(r['status']=='running')
        time.sleep(1.1)
        check(tasks.once())

def run():
    with connect() as c:
        check(c.execute('SELECT count(*) n FROM tasks').fetchone()['n']==0)
    for index,point in enumerate(('claim','read','calculated','publishing','before_commit','after_commit')):
        inv='FAIL'+str(index)
        raw={p.name:base64.b64encode(p.read_bytes().replace(b'INV11',inv.encode())).decode()
             for p in SAMPLE.glob('*.csv') if p.name!='alternative.csv'}
        body=dict(files=raw,as_of='2026-12-18')
        first=submit('preview',body,'preview-'+inv)
        if index<3:
            execute_fault(point,inv,first)
        else:
            check(tasks.once())
        b=snapshot(inv,first)
        check(b['status']=='done' and not b['active'])
        pub=dict(id=b['batch_id'],note='')
        second=submit('publish',pub,'publish-'+inv)
        if index>=3:
            execute_fault(point,inv,second)
        else:
            check(tasks.once())
        check(submit('publish',pub,'publish-'+inv)==second)
        check(submit('preview',body,'preview-'+inv)==first)
        r=snapshot(inv,second)
        check(r['batches']==r['active']==r['jobs']==r['publishes']==1)
        check([r['raw'],r['due'],r['cap']]==[2000,1400,600] and r['status']=='done')
        evidence('recovered',invoice=inv,replay_id=second,**r)
    def transient(p):
        if p=='read':
            raise TimeoutError
    tid=submit('preview',body,'temporary-retry')
    for i in range(3):
        check(tasks.once(transient))
        r=snapshot(inv,tid)
        check(r['status']==('retry' if i<2 else 'failed'))
        evidence('timeout',**r)
        if i<2:
            check(not tasks.once())
            time.sleep(2**i+.1)
    with connect() as c:
        tasks.retry(c,actor(c,'manager'),tid)
    check(tasks.once())
    check(snapshot(inv,tid)['status']=='done')
    evidence('manual-retry',**snapshot(inv,tid))
    print('PASS six crash points, replay, delayed retry, supervisor recovery')

if __name__=='__main__':
    check(HOME.name.startswith('qaf'))
    if len(sys.argv)==2:
        def crash(p):
            if p==sys.argv[1]:
                os._exit(71)
        tasks.once(crash,seconds=1)
        sys.exit(2)
    run()
