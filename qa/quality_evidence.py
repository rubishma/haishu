"""Compare every materialized large parcel with an independent Python projection."""
from collections import defaultdict
from pathlib import Path
import json
import re
import sys
import time
from benchmark6 import db, ROOT
from http_accept import check


def audit(instance):
    check(re.fullmatch(r'qa(dense01|sizequality|size09|scope01|sizeui[0-9]+)',instance),'isolated only')
    with db.connect(False,ROOT/'runs'/instance) as c:
        c.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
        check(not c.execute("SELECT has_table_privilege('ticket_evidence','UPDATE,INSERT,DELETE') AS edit").fetchone()['edit'],'writable')
        ids=c.execute('SELECT batch_id FROM import_briefs WHERE large ORDER BY batch_id').fetchall()
        check(ids,'need large imports')
        for row in ids:
            compare(c,row['batch_id'])
        print(json.dumps(c.execute("""SELECT pg_total_relation_size('ticket_evidence') evidence_bytes,
              pg_database_size(current_database()) db_bytes""").fetchone()))


def compare(c,bid):
    start=time.perf_counter()
    p=c.execute('SELECT payload FROM imports WHERE id=%s',(bid,)).fetchone()['payload']
    decoded=round(1000*(time.perf_counter()-start),3)
    grouped=defaultdict(lambda:defaultdict(list))
    keys=defaultdict(set)
    for link in p['tables']['items']:
        keys[link['order_id'],link['item']].add(link['parcel'])
    for src,names in [(p['tables'],('items','parcels','invoice','orders')),
                      (p['results'],('charges','findings','fulfillment')),(p,('tickets',))]:
        for name in names:
            for r in src.pop(name):
                targets=keys[r['order_id'],r['item']] if name in ('orders','fulfillment') else (r['parcel'],)
                for key in targets:
                    grouped[key][name].append(r)
    count=len(grouped)
    header=c.execute("SELECT data FROM ticket_evidence WHERE batch_id=%s AND parcel=''",(bid,)).fetchone()
    check(header and header['data']==p,'different control or metadata')
    multi=0
    with c.cursor(name='verify_coverage') as cur:
        cur.execute("SELECT parcel,data FROM ticket_evidence WHERE batch_id=%s AND parcel<>''",(bid,))
        for r in cur:
            expected=grouped.pop(r['parcel'])
            check(r['data']==expected,'different parcel '+r['parcel'])
            multi+=len(expected['findings'])>1
    check(not grouped,'missing projection')
    print(json.dumps(dict(bid=bid,parcels=count,multiple_fees=multi,
                          shared_orders=sum(len(v)>1 for v in keys.values()),full_fetch_decode_ms=decoded)),flush=True)


if __name__=='__main__':
    audit(sys.argv[1])
