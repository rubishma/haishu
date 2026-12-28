"""Local-only negative and continuity tests. Invoked after core phase 4 matrix."""
import json,sys,uuid,concurrent.futures
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from haishu.web import db,service as s,bridge,advice
from http_accept import Client,check,passed,target,verify_open

def run(port,recovered=False):
    home=db.HOME
    check(home.name.startswith('qa') and Client(port).get('/health')['instance']==home.name,'QA only')
    keys=json.loads((home/'accounts.json').read_text())
    def login(n):
        return Client(port).login(n,keys[n])
    user=login('clerk')
    route=target(user.get('/api/desk'))
    verify_open(user.get(route))
    first=user.get(route+'/assist')
    check(first['sync']['writes']==2 and first['sync']['note'],'original manual notes and version')
    check(first['draft']['open_cents']==200 and '$4.00' in first['draft']['text'],'financial facts')
    if recovered:
        with db.connect() as c:
            counts=[c.execute('SELECT count(*) n FROM '+t).fetchone()['n'] for t in ('mock_sheet','sync_links')]
            check(counts==[2,2],'restored association mismatch')
        passed('v5 independent restore preserved notes, 2 links and 2 sheet records, open 200')
        return
    for mode in ('invalid','offline'):
        d=user.get(route+'/assist?mode='+mode)['draft']
        check(d['fallback'] and d['mode']=='template' and d['text']==first['draft']['text'],'unsafe fallback')
    user.request(route+'/assist?mode=external',allowed=(400,))
    passed('unavailable and invalid simulated planner fall back to deterministic facts')
    sample=ROOT/'outputs'/'第一阶段_v1.0_20261226'/'复现'/'单据'
    files={p.name:p.read_text(encoding='utf-8-sig').replace('INV11','GAP5') for p in sample.glob('*.csv')
           if p.name not in ('alternative.csv','credits.csv','receipts.csv')}
    b=user.post('/api/preview',dict(as_of='2026-12-18'),files=files,form=True)
    user.post('/api/batches/'+str(b['id'])+'/publish',{})
    ticket=next(t for t in user.get('/api/desk')['tickets'] if t['invoice']=='GAP5')
    path='/api/tickets/'+str(ticket['id'])
    ver=ticket['version']
    missing=user.get(path+'/assist?mode=mock')
    check(missing['draft']['verdict']=='补证' and missing['draft']['open_cents'] is None and
          not any(f['id'] in ('applied','accepted','open') for f in missing['facts']),'missing receipt promoted')
    for scenario in ('offline','limited','denied','incomplete'):
        r=user.post(path+'/bridge/push',dict(version=ver,scenario=scenario))
        check(r['status']=='blocked' and r['writes']==0,'unexpected external write')
    user.request(path+'/bridge/push',dict(version=ver,scenario='normal',amount=0),allowed=(400,))
    user.post(path+'/claim',dict(version=ver))
    ver+=1
    user.request(path+'/bridge/push',dict(version=ver-1,scenario='normal'),allowed=(409,))
    passed('missing receipt requests evidence. Offline / limited / denied / incomplete: zero inserts, local claim works')
    with db.connect() as c:
        u=c.execute("SELECT name,role,tenant,shop FROM members WHERE name='clerk'").fetchone()
        fresh=s.tickets(c,u,ticket['id'])
        bridge.change(c,u,fresh,'push',dict(version=ver,scenario='normal'))
        c.rollback()  # sheet committed, local acknowledgement transaction interrupted
    check(user.get(path+'/assist')['sync']['status']=='unknown','orphan not detected')
    r=user.post(path+'/bridge/push',dict(version=ver,scenario='normal'))
    check(r['status']=='unknown' and r['writes']==1,'orphan was rewritten')
    r=user.post(path+'/bridge/check',dict(version=ver,scenario='normal'))
    check(r['status']=='linked' and r['writes']==1,'reconciliation failed')
    user.post(path+'/note',dict(version=ver,note='manual follow-up, never part of sheet fields'))
    ver+=1
    managers=[login('manager'),login('manager2')]
    with concurrent.futures.ThreadPoolExecutor(2) as pool:
        results=list(pool.map(lambda m:m.post(path+'/bridge/push',dict(version=ver,scenario='normal')),managers))
    check(all(r['writes']==2 and r['remote_count']==1 for r in results),'concurrent updates duplicated')
    with db.connect() as c:
        for r in c.execute('SELECT fields FROM mock_sheet'):
            check(set(r['fields'])=={'state','currency','approved','applied','open'},'unexpected payload field')
    passed('lost local transaction after sheet commit reconciled; competing updates one write, five machine fields only')
    with db.connect() as c:
        original=s.tickets(c,u,int(route.split('/')[-1]))
        for mode in ('mock','template'):
            x=advice.explain(c,u,original,mode)
            check(any(r.startswith('credits.csv:') for r in x['draft']['refs']),'no credit')
    verify_open(user.get(route))
    passed('approved evidence and unrelated ticket balances preserved')

if __name__=='__main__':
    run(int(sys.argv[1]),'--recovered' in sys.argv)
