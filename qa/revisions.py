"""Additional checks for the dedicated QA instance, following http_accept.py."""
from pathlib import Path
import sys
import os
import json
from http_accept import Client, target, check, verify_open, passed
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from haishu.web.db import connect, HOME
from psycopg.errors import InsufficientPrivilege

def main(port):
    check(HOME.name.startswith('qa'),'dedicated QA instance required')
    keys=json.loads((HOME/'accounts.json').read_text(encoding='utf-8'))
    clerk,manager,f1,reader=[Client(port).login(n,keys[n]) for n in ('clerk','manager','finance1','auditor')]
    sample=ROOT/'outputs'/'第一阶段_v1.0_20261226'/'复现'/'单据'
    source={p.name:p.read_text(encoding='utf-8-sig') for p in sample.glob('*.csv') if p.name!='alternative.csv'}
    correction=(sample/'alternative.csv').read_text(encoding='utf-8-sig')
    desk=clerk.get('/api/desk')
    route=target(desk)
    current=clerk.get(route)
    old=current['ticket']['batch_id']
    version=current['ticket']['version']
    f1.request(route+'/apply',dict(version=version,credit='DEC-08',amount_cents=1),allowed=(400,))
    f1.request(route+'/apply',dict(version=version,credit='DEC-08'),allowed=(409,))
    f1.request(route+'/apply',dict(version=version,credit='DEC-07'),allowed=(409,))
    clerk.request(route+'/apply',dict(version=version,credit='DEC-08'),allowed=(403,))
    reader.request('/api/preview',dict(sample='true',as_of='2026-12-18'),form=True,allowed=(403,))
    passed('forged amount, reuse of reversed/used credit, wrong role and auditor upload denied')

    def load(files,day='2026-12-18'):
        return clerk.post('/api/preview',{'as_of':day},form=True,files=files)
    def pub(b):
        return '/api/batches/'+str(b['id'])+'/publish'
    bad=load({k:v for k,v in source.items() if k!='controls.csv'})
    check(bad['blocked'],'missing controls not blocked')
    manager.request(pub(bad),{},allowed=(409,))
    lines=source['invoice.csv'].splitlines()
    replay=load(dict(source,**{'invoice.csv':'\n'.join([lines[0]]+lines[:0:-1])+'\n'}))
    check(replay['id']==old,'reordered invoice not idempotent')
    prior=load(source,'2026-11-30')
    check(prior['status']=='history' and prior['summary']['applied_cents']==0,'historic date')
    manager.request(pub(prior),{'note':'QA'},allowed=(409,))
    check(clerk.get(route)['ticket']['version']==version,'historical read changed current state')
    passed('missing control isolated, reordered input reuses batch, November historical read cannot publish')

    changed=load(dict(source,**{'alternative.csv':correction}))
    check(changed['summary']['due_cents']==2000,'expected revised due 2000')
    manager.request(pub(changed),{'note':'new evidence'},allowed=(409,))
    check(clerk.get(route)==current,'failed migration changed ledger, event history or version')
    changed_rate=load(dict(source,**{'rates.csv':source['rates.csv'].replace('C1-1/C1-2','NEW-CLAUSE')}))
    manager.request(pub(changed_rate),{'note':'new clause'},allowed=(409,))
    check(clerk.get(route)==current,'changed tariff clause leaked through approval')
    stable=load(source,'2026-12-19')
    clerk.request(pub(stable),{'note':'QA'},allowed=(403,))
    manager.request(pub(stable),{},allowed=(400,))
    manager.post(pub(stable),{'note':'QA: verify ledger carry across next reporting date'})
    verify_open(clerk.get(route))
    check(clerk.get('/api/batches/'+str(old))['status']=='history','old batch not archived')
    manager.request(pub(changed),{'note':'stale'},allowed=(409,))
    passed('financially incompatible revision rolled back; reason and supervisor required; stable carry and stale preview')

    clean={k:v.replace('INV11','QA13') for k,v in source.items() if k not in ('credits.csv','receipts.csv')}
    initial=load(clean)
    clerk.post(pub(initial),{})
    todo=next(t for t in clerk.get('/api/desk')['tickets'] if t['invoice']=='QA13')
    path='/api/tickets/'+str(todo['id'])
    clerk.post(path+'/claim',{'version':todo['version']})
    corrected=load(dict(clean,**{'alternative.csv':correction}))
    check(corrected['summary']['due_cents']==2000 and not corrected['tickets'],'correction mismatch')
    manager.post(pub(corrected),{'note':'QA: W3 + MAP3 identify P03'})
    archived=clerk.get(path)
    check(archived['ticket']['status']=='frozen' and archived['ticket']['batch_state']=='history','archive missing')
    clerk.request(path+'/note',{'note':'refused','version':archived['ticket']['version']},allowed=(409,))
    check(clerk.get(path)==archived,'read-only history changed')
    check(any(e['action']=='snapshot' and e['snapshot']['owner']=='clerk' for e in archived['events']),'snapshot missing')
    check(reader.get('/api/batches/'+str(initial['id']))['summary']['due_cents']==1400,'prior due overwritten')
    passed('unapproved correction 1400 to 2000, prior owner and snapshot preserved, historical mutation denied')
    for table in ('documents','audit','requests','allocations','acknowledgments','reversals'):
        for statement in ('DELETE FROM '+table+' WHERE false','UPDATE '+table+' SET '+
                          {'documents':'name=name','audit':'actor=actor','requests':'token=token',
                           'allocations':'actor=actor','acknowledgments':'actor=actor','reversals':'actor=actor'}[table]+' WHERE false'):
            try:
                with connect() as c:
                    c.execute(statement)
            except InsufficientPrivilege:
                continue
            raise AssertionError('web role can rewrite '+table)
    reader.post('/api/logout',{})
    reader.request('/api/desk',allowed=(401,))
    passed('12 update/delete attempts denied by PostgreSQL web role; logout invalidates session')

if __name__=='__main__':
    main(int(sys.argv[1]))
