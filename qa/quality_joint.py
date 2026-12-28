"""Isolated transactional cases: one order split, two fees, missing derived row, reassignment."""
from copy import deepcopy
import json
from pathlib import Path
import tempfile
from fastapi import HTTPException
from quality_density import AS_OF, ROOT, check, db, fixture
from haishu.web import large,large_engine,service as s


def main():
    home=ROOT/'runs'/'qascope01'
    check(json.loads((home/'local.json').read_text())['port']==48496,'not the synthetic scope cluster')
    with tempfile.TemporaryDirectory(dir=home) as folder,db.connect(True,home) as c:
        try:
            base=Path(folder)
            fixture(base,2,2)
            def update(name,fn):
                path=base/(name+'.csv')
                path.write_bytes(fn(path.read_text()).encode())
            update('orders',lambda x:'\n'.join(x.replace(',S,1,0,',',S,2,0,').splitlines()[:2])+'\n')
            update('items',lambda x:x.replace(',O1,',',O0,'))
            update('parcels',lambda x:x.replace(',0,Z0,',',1,Z0,'))
            def user(actor):
                return c.execute('SELECT tenant,shop,role,name FROM members WHERE name=%s',(actor,)).fetchone()
            u=user('clerk')
            data=large_engine.calculate(base,AS_OF,u['shop'])
            data.update(large=True)
            check(len(data['tickets'])==3,'two base differences and one missing remote charge')
            bid=s.preview(c,u,{},data)['id']
            s.publish(c,u,bid,'')
            batch=s.batch(c,u,bid)
            jobs=[t for t in s.tickets(c,u) if t['batch_id']==bid]
            check(len(jobs)==3,'publication')
            for t in jobs:
                wanted=deepcopy(batch)
                large.narrow(wanted['payload'],t['parcel'])
                check(large.ticket_batch(c,u,bid,t)==wanted,'projection differs')
            def reject(actor,t,code):
                try:
                    large.ticket_batch(c,user(actor),bid,t)
                except HTTPException as err:
                    check(err.status_code==code,'denial')
                else:
                    raise AssertionError('missing denial')
            reject('clerk2',jobs[0],404)
            reject('other',jobs[0],404)
            t=jobs[0]
            s.change(c,u,t['id'],'claim',{'version':t['version']})
            own=s.desk_page(c,u,status='claimed',mine=True,q=t['invoice'])
            check(own['total']==1 and own['tickets'][0]['id']==t['id'] and
                  own['stats']['claimed']==1 and not s.desk_page(c,user('manager'),mine=True)['tickets'],'live filter')
            c.execute("UPDATE ticket_evidence SET parcel='held' WHERE batch_id=%s AND parcel=%s",
                      (bid,t['parcel']))
            reject('clerk',t,409)
            print('PASS shared order, 2 parcels, 3 tickets, absent charge, live claim, mine, 404/404/409')
        finally:
            c.rollback()
        check(not c.execute('SELECT 1 FROM imports WHERE id=%s',(bid,)).fetchone(),'rollback')
        print('PASS rolled back')


if __name__=='__main__':
    main()
