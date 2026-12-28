"""Supplement, not a substitute for scale_soak. Fresh server on finished quality_density DB."""
import json
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
import sys
from threading import Barrier
import time

from scale_soak import Client, ROOT, check, db, sample, stats


def run(port,stream):
    name='qadense01'
    home=ROOT/'runs'/name
    check(Client(port).get('/health')['instance']==name and sample()[2]>3072,'wrong instance or low memory')
    accounts=json.loads((home/'accounts.json').read_text())
    with db.connect(False,home) as conn:
        conn.execute('SET TRANSACTION READ ONLY')
        rows=conn.execute("""SELECT id,batch_id,spec->>'parcel' AS parcel,spec->'source_rows' AS source,
                             spec->>'code' AS code FROM jobs WHERE tenant='T1' AND shop='S1'
                             AND invoice='D20000X20000' ORDER BY id LIMIT 200""").fetchall()
        check(len(rows)==200 and conn.execute('SELECT count(*) n FROM jobs').fetchone()['n']==36000,'density fixture')

    def log(phase,**values):
        print(json.dumps(dict(phase=phase,utc=datetime.now(timezone.utc).isoformat(),**values)),file=stream,flush=True)

    def call(i):
        job=rows[wave*20+i]
        path=f"/api/batches/{job['batch_id']}?ticket={job['id']}"
        if route=='assist':
            path=f"/api/tickets/{job['id']}/assist"
        code,ok=0,False
        gate.wait(timeout=15)
        start=time.perf_counter()
        try:
            code,reply=clients[i].request(path,allowed=range(100,600))
            ms=(time.perf_counter()-start)*1000
            if code==200 and route=='evidence':
                item,=reply['tables']['invoice']
                finding,=reply['results']['findings']
                ok=(item['_row']==job['source'][0] and finding['parcel']==item['parcel']==job['parcel']
                    and finding['code']==job['code'] and finding['due_cents']==600
                    and finding['actual_cents']==(601 if job['code']=='EXCESS' else 599))
            elif code==200:
                refs=[ref for ref in reply['draft']['refs'] if ref.startswith('invoice.csv:')]
                ok=refs==['invoice.csv:'+str(job['source'][0])]
        except Exception:
            ms=(time.perf_counter()-start)*1000
        return dict(index=i,route=route,wave=wave+1,ticket=job['id'],code=code,ms=round(ms,3),ok=ok)

    clients=[]
    records=[]
    log('setup',waves=10,clients=20,rest=1.5,query='first 200 jobs of D20000X20000 by id')
    try:
        for _ in range(20):
            clients.append(Client(port).login('clerk',accounts['clerk']))
        check(len({tuple(c.cookies.items()) for c in clients})==20,'distinct sessions')
        with ThreadPoolExecutor(max_workers=20) as pool:
            for wave in range(10):
                check(sample()[2]>2048,'resource guard')
                gate=Barrier(20)
                route='assist' if wave%2 else 'evidence'
                group=list(pool.map(call,range(20)))
                for record in group:
                    log('request',**record)
                log('wave',wave=wave+1,route=route,free_mib=sample()[2],**stats(group))
                records.extend(group)
                if wave<9:
                    time.sleep(1.5)
    finally:
        for cl in clients:
            cl.post('/api/logout',{})
    log('summary',**stats(records))
    check(all(r['ok'] for r in records),'content or status errors')


if __name__=='__main__':
    with Path(sys.argv[2]).open('x',encoding='utf8') as stream:
        run(int(sys.argv[1]),stream)
