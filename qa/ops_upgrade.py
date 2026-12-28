"""Restore and rollback assertions for two synthetic Git archives, no shared running database."""
from pathlib import Path
from hashlib import sha256
import sys
import json
from http_accept import check,Client
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from haishu.web import backup, db

PORTS={'qasizelegacy':8893,'qasizequality':8898,'qasizeback':8899}


def log(event,**values):
    print(json.dumps(dict(event=event,**values),ensure_ascii=False),flush=True)


def restore(name,path):
    check(name!='qasizelegacy','source cannot be modified')
    home=backup.home(name)
    check(not (home/'http.json').exists(),'fresh only')
    bad=path.with_name('truncated-'+path.name)
    with bad.open('xb') as stream:
        stream.write(path.read_bytes()[:-12])
    for artifact,expected in [(bad,'checksum'),(path,None),(path,'not empty')]:
        try:
            result=backup.restore(artifact,name)
            check(not expected and result['ok'],'unexpected restore')
            log('restored',schema=backup.verify(path)['version'],elapsed_ms=result['elapsed_ms'],
                counts=result['counts'],balances=result['balances'],last=result['last_event']['id'])
        except ValueError as exc:
            check(expected and expected in str(exc),str(exc))
            with db.connect(True,home) as c:
                n=c.execute('SELECT count(*) n FROM imports').fetchone()['n']
                check(n==(0 if expected=='checksum' else 9),'partial restore')
            log('rejected',cause=expected,imports=n)
    with db.connect(True,home) as c:
        check(c.execute('SELECT count(*) n FROM sessions').fetchone()['n']==0,'restored sessions')
        check(backup.schema(c)==6,'unexpected schema')
    check(backup.compare(name,path)['ok'],'backup comparison')
    log('verified',no_sessions=True,backup=backup.digest(path),all_tables=True)


def live(name,path,mode):
    port=PORTS[name]
    home=backup.home(name)
    check(Client(port).get('/health')['instance']==name,'instance')
    credentials=json.loads((home/'accounts.json').read_bytes())
    users=[]
    try:
        for user in ('clerk','other','clerk2'):
            users.append(Client(port).login(user,credentials[user]))
        cl=users[0]
        check(backup.compare(name,path)['ok'],'changed on start')
        desk=cl.get('/api/desk')
        jobs=desk['tickets']
        check(len(jobs)==161,'jobs')
        case,=[x for x in jobs if x['invoice']=='AUDIT99']
        detail=cl.get('/api/tickets/'+str(case['id']))
        check([case[k] for k in ('confirmed_cents','applied_cents','outstanding_cents','status')]==
              [600,201,399,'partial'] and len(detail['allocations'])==2 and
              sum(a['amount_cents'] for a in detail['allocations'] if not a['reversed'])==201,'balance')
        large=[j for j in jobs if j['invoice']=='SC10000-61227']
        check(len(large)==160,'large jobs')
        job=large[0]
        route='/api/tickets/'+str(job['id'])
        base='/api/batches/'+str(job['batch_id'])
        evidence=base+'?ticket='+str(job['id'])
        source=base+'/files/invoice.csv'
        data=cl.get(evidence)
        check(data['evidence_parcel']==job['parcel'] and
              [r['_row'] for r in data['tables']['invoice']]==job['source_rows'],'parcel evidence')
        raw=cl.request(source,raw=True)[1]
        digest=sha256(raw).hexdigest()
        check(digest==data['files']['invoice']['sha256'] and len(raw.splitlines())==10001,'source')
        for outsider in users[1:]:
            check(not outsider.get('/api/desk')['tickets'],'foreign tickets')
            for p in [source,evidence,route]:
                outsider.request(p,allowed=[404])
        check(job['status']==('claimed' if mode=='back' else 'open'),'claim checkpoint')
        if mode=='upgrade':
            check(cl.get('/api/desk/page')['total']==161,'page')
            body=dict(version=job['version'])
            for _ in range(2):
                cl.post(route+'/claim',body,key='ops-round3-claim')
            changed=cl.get(route)['ticket']
            check(changed['status']=='claimed' and changed['version']==job['version']+1,'claim replay')
            check(not backup.compare(name,path)['ok'],'old backup must detect the new write')
            log('post_upgrade_write',job=job['id'],version=changed['version'],stale_backup_equal=False)
        else:
            check(backup.compare(name,path)['ok'],'changed after read')
        log('live',mode=mode,instance=name,confirmed=600,applied=201,outstanding=399,
            tickets=161,source_sha256=digest,source_rows=10000,job=job['id'],status_at_login=job['status'],
            version=job['version'],isolation_404=6)
    finally:
        for client in users:
            client.post('/api/logout',{})


if __name__=='__main__':
    op,target,filename=sys.argv[1:]
    check((op,target) in {('restore','qasizequality'),('restore','qasizeback'),
          ('upgrade','qasizequality'),('back','qasizeback'),('original','qasizelegacy')},'isolated only')
    path=Path(filename)
    check(backup.verify(path)['version']==6,'trusted synthetic v6 only')
    if op=='restore':
        restore(target,path)
    else:
        live(target,path,op)
