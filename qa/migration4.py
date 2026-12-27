"""Build an isolated v3 fixture, migrate to a fresh v4 target, restore an independent v3 rollback."""
import sys,secrets,json,hashlib
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from psycopg import sql
from haishu.web import db,service as s,backup,staging
from haishu.web.app import SAMPLE
from http_accept import check,passed

def old_cluster(name):
    h=backup.home(name)
    cfg=json.loads((h/'local.json').read_text())
    schema=(db.HERE/'schema.sql').read_bytes()
    check(hashlib.sha256(schema).hexdigest()=='f66f09b266107818e76da86b360a5dffb260ed548b41806fee535444823727a5','v3 schema changed')
    with db.connect(True,h) as c:
        check(not c.execute("SELECT to_regclass('public.members') t").fetchone()['t'],'existing cluster')
        c.execute(sql.SQL('CREATE ROLE hs_app LOGIN PASSWORD {}').format(sql.Literal(cfg['app'])))
        c.execute(schema.decode())
        for n,role in db.USERS.items():
            if n not in db.S2:
                c.execute("INSERT INTO members VALUES (%s,%s,'S1',%s,%s)",
                          (n,'T2' if n=='other' else 'T1',role,db.password(secrets.token_hex(12),secrets.token_hex(8))))

def run(source,target,rollback):
    check(all(x.startswith('qam') for x in (source,target,rollback)),'migration QA only')
    old_cluster(source)
    old_cluster(rollback)
    raw={p.name:p.read_bytes() for p in SAMPLE.glob('*.csv') if p.name!='alternative.csv'}
    with db.connect(False,backup.home(source)) as c:
        def user(n):
            return c.execute('SELECT name,role,tenant,shop FROM members WHERE name=%s',(n,)).fetchone()
        u=user('clerk')
        b=s.preview(c,u,raw,staging.stage(raw,'2026-12-18'))
        s.publish(c,u,b['id'],'')
        t=s.tickets(c,u)[0]
        for actor,op,data in [('clerk','claim',{}),('clerk','submit',dict(note='prior evidence')),
                ('manager','approve',dict(receipt='ACK6')),('finance1','apply',dict(credit='DEC-07'))]:
            s.change(c,user(actor),t['id'],op,dict(version=s.tickets(c,u)[0]['version'],**data))
    path=backup.create(source)
    for name,v in [(target,backup.CURRENT),(rollback,3)]:
        r=backup.restore(path,name)
        with db.connect(True,backup.home(name)) as c:
            check(backup.schema(c)==v,'schema version')
        check(r['ok'] and r['balances'][0]['outstanding']==200 and backup.compare(name,path)['ok'],'migration mismatch')
        print('v3 -> v'+str(v),r['balances'],r['counts'],'elapsed_ms',r['elapsed_ms'])
    check(backup.compare(source,path)['ok'],'source changed')
    passed('v3 frozen snapshot to fresh v4 and independent v3 rollback; source unchanged')

if __name__=='__main__':
    run(*sys.argv[1:])
