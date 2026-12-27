"""Read-only audit for the fixed one-charge-per-group benchmark6 fixture only."""
import csv, hashlib, io, json, re, sys
from decimal import Decimal
from pathlib import Path
from collections import Counter
from compare6 import require, audit
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from haishu.web import db

def reconcile(c, i, bid, files):
    source={r['name']:bytes(r['raw']) for r in c.execute(
        'SELECT name,raw FROM documents WHERE batch_id=%s',(bid,))}
    require({k:hashlib.sha256(v).hexdigest() for k,v in source.items()}==files,'document bytes')
    inputs=csv.DictReader(io.StringIO(source['invoice.csv'].decode('utf-8-sig')))
    expected={}
    for r in inputs:
        line=r['line']
        bill=int(100*Decimal(r['amount']))
        # Independent oracle: the fixture has one rate and one line per parcel+fee.
        due={'BASE':600,'REMOTE':200}[r['fee']]
        status='EXCESS' if bill>due else 'SHORT' if bill<due else 'OK'
        require(line not in expected and r['invoice']==f'LOAD{i:02}' and r['currency']=='USD','fixture')
        expected[line]=(r['parcel'],r['fee'],bill,due,bill-due,status)
    require(len(expected)==10000,'coverage')
    row=c.execute("""SELECT payload->'results'->'findings' AS entries FROM imports
        WHERE tenant='T1' AND shop='S1' AND id=%s AND status='active'""",(bid,)).fetchone()
    actual={}
    for f in row['entries']:
        line,=json.loads(f['lines'])
        require(line not in actual,'duplicate finding')
        actual[line]=tuple(f[k] for k in ('parcel','fee','actual_cents','due_cents','delta_cents','code'))
    needed=Counter((line,v[0],v[1],v[-1]) for line,v in expected.items() if v[-1]!='OK')
    observed=Counter()
    for job in c.execute('SELECT spec FROM jobs WHERE batch_id=%s',(bid,)):
        t=job['spec']
        line,=t['lines']
        observed[(line,t['parcel'],t['fee'],t['code'])]+=1
    misses=needed-observed
    diff=sorted(k for k in expected.keys()|actual.keys() if expected.get(k)!=actual.get(k))
    missed=[abs(expected[k[0]][4]) for k in misses.elements()]
    return dict(round=i,batch=bid,checked=len(expected),documents=len(files),
                counts=dict(Counter(v[-1] for v in expected.values())),
                finding_mismatch=diff,required=sum(needed.values()),tickets=sum(observed.values()),
                missing=list(misses.elements()),unneeded=list((observed-needed).elements()),
                missed_cents=sum(missed),largest_missed_cents=max(missed,default=0),
                ok=expected==actual and observed==needed and len(needed)==160)

if __name__=='__main__':
    path,target=map(Path,sys.argv[1:])
    audit(path)
    rows=[json.loads(s) for s in path.read_text(encoding='utf8').splitlines()]
    instance=rows[0]['instance']
    require(re.fullmatch('qap[a-f0-9]{8}',instance),'QA only')
    inputs={r['round']:r['files'] for r in rows if r['phase']=='input'}
    with db.connect(False,ROOT/'runs'/instance) as c:
        c.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
        results=[reconcile(c,r['round'],r['batch'],inputs[r['round']]) for r in rows if r['phase']=='import']
    with target.open('x',encoding='utf8') as f:
        json.dump(dict(instance=instance,results=results),f,indent=2)
        f.write('\n')
    require(all(r['ok'] for r in results),'mismatch')
    print('PASS',instance,'50000 original invoice lines, 800 tickets, all file hashes')
