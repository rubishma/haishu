"""Independent SQL vs loopback page API on the existing 36,000-ticket QA fixture.

python -B qa/quality_pages.py 8897 OUTPUT.jsonl
No business writes. Only dedicated login sessions are created and logged out.
"""
from collections import Counter
from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib
import importlib.util
import json
from pathlib import Path
from statistics import median
import subprocess
import sys
from time import perf_counter
from urllib.parse import urlencode

from http_accept import Client, check

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
INSTANCE = 'qadense01'
HOME = ROOT/'runs'/INSTANCE
ENDPOINT = '/api/desk/page'
STATES = {'open','claimed','submitted','approved','excluded','partial','closed','frozen'}
BAD = [{'limit':0},{'limit':201},{'limit':-1},{'limit':'1.5'},
       {'before':0},{'before':-1},{'before':2**63},{'before':'abc'},
       {'status':'not-a-state'},{'mine':'not-a-boolean'}]
# Deliberately use lower case, substrings, literal LIKE metacharacters, a
# non-matching query, and a combined predicate spanning more than one page.
FILTERS = [
    {'q':'d20000x20000'}, {'q':'p19'}, {'q':'o19'}, {'q':'l19'},
    {'q':'base'}, {'q':'short'}, {'q':'多收'}, {'q':'%'}, {'q':'_'},
    {'q':'no-such-invoice'}, {'status':'open'}, {'status':'closed'},
    {'q':'P19','status':'open'}, {'mine':True}, {'mine':False,'q':'excess'},
]


def reference(user):
    """Read base tables independently of job_view, app search and page SQL."""
    from haishu.web.db import connect
    with connect(False,HOME) as c:
        c.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
        scope = c.execute('SELECT tenant,shop FROM members WHERE name=%s',(user,)).fetchone()
        check(scope is not None,'missing fixture identity')
        rows = c.execute("""WITH paid AS (
                SELECT a.job_id,sum(a.amount_cents)::bigint AS amount
                FROM allocations a LEFT JOIN reversals r ON r.allocation_id=a.id
                WHERE r.allocation_id IS NULL GROUP BY a.job_id
            )
            SELECT j.*,b.status AS batch_state,a.accepted AS confirmed_cents,
                   a.receipt,a.line,a.basis AS proof,coalesce(p.amount,0) AS applied_cents,
                   a.accepted-coalesce(p.amount,0) AS outstanding_cents
            FROM jobs j JOIN imports b ON (b.id,b.tenant,b.shop)=(j.batch_id,j.tenant,j.shop)
            LEFT JOIN acknowledgments a ON a.job_id=j.id LEFT JOIN paid p ON p.job_id=j.id
            WHERE j.tenant=%s AND j.shop=%s AND b.status='active'
            ORDER BY j.id DESC""",(scope['tenant'],scope['shop'])).fetchall()
    for r in rows:
        r['created'] = r['created'].isoformat()
        fields = r.pop('spec')
        check(not fields.keys() & r.keys(),'unexpected job/spec field overlap')
        r.update(fields)
    return rows


def matches(t, user, **filters):
    if filters.get('mine') and t['owner'] != user:
        return False
    if filters.get('status') and t['status'] != filters['status']:
        return False
    term = filters.get('q','').casefold()
    if not term:
        return True
    fields = ('invoice','parcel','owner','id','fee','reason','code')
    values = [t.get(k) for k in fields]+t.get('orders',[])+t.get('lines',[])
    return any(term in str(v).casefold() for v in values if v is not None)


def run(port, out):
    check(port==8897 and Client(port).get('/health')['instance']==INSTANCE,'wrong fixture')
    keys = json.loads((HOME/'accounts.json').read_text(encoding='utf-8'))
    out.parent.mkdir(parents=True,exist_ok=True)
    with out.open('x',encoding='utf-8') as stream:
        def log(event,**kw):
            print(json.dumps(dict(utc=datetime.now(timezone.utc).isoformat(),event=event,**kw),
                             ensure_ascii=False),file=stream,flush=True)

        @contextmanager
        def login(user):
            client = Client(port).login(user,keys[user])
            try:
                yield client
            finally:
                client.post('/api/logout',{})

        def page(client,group,expected,stats,limit,offset=0,before=None,**filters):
            params = {'limit':limit,**filters}
            if before is not None:
                params['before'] = before
            path = ENDPOINT+'?'+urlencode({k:str(v).lower() if type(v) is bool else v for k,v in params.items()})
            start = perf_counter()
            code, raw = client.request(path,raw=True,allowed=range(100,600))
            elapsed = round((perf_counter()-start)*1000,3)
            info = dict(group=group,params=params,http=code,bytes=len(raw),ms=elapsed)
            if code!=200:
                log('http_failure',**info)
                check(False,'unexpected page status '+str(code))
            parse_start = perf_counter()
            data = json.loads(raw)
            parse_ms = round((perf_counter()-parse_start)*1000,3)
            got = data.get('tickets',[])
            want = expected[offset:offset+limit]
            cursor = want[-1]['id'] if offset+limit<len(expected) else None
            log('page',**info,parse_ms=parse_ms,returned=len(got),expected=len(want),
                total=data.get('total'),expected_total=len(expected),next_before=data.get('next_before'),
                expected_next=cursor,first_id=got[0]['id'] if got else None,
                last_id=got[-1]['id'] if got else None,all_fields_equal=got==want)
            check(set(data)=={'tickets','stats','total','next_before'},'unexpected response shape')
            check(type(data['total']) is int and data['total']==len(expected),'filtered total changed')
            check(data['next_before']==cursor,'cursor mismatch')
            check(set(data['stats'])<=STATES and
                  all(type(data['stats'].get(k,0)) is int and data['stats'].get(k,0)==stats[k]
                      for k in STATES),'unexpected store-wide status counts')
            check(len(got)==len(want),'page size')
            for actual,row in zip(got,want):
                if actual!=row or any(type(v)!=type(row[k]) for k,v in actual.items()):
                    names = sorted(k for k in set(actual)|set(row)
                                   if k not in row or k not in actual or actual[k]!=row[k]
                                   or type(actual[k])!=type(row[k]))
                    log('mismatch',expected_id=row['id'],actual_id=actual.get('id'),fields=names)
                    check(False,'page field mismatch '+str(names))
            return data,info

        try:
            log('start',instance=INSTANCE,port=port,expected=36000,
                timing='fresh HTTP connection through body read, excludes JSON parsing and login')
            status,_ = Client(port).request(ENDPOINT,allowed=(401,))
            log('anonymous',http=status)
            with login('clerk') as cl:
                rows = reference('clerk')
                stats = Counter(r['status'] for r in rows)
                check(len(rows)==36000 and all(r['tenant']=='T1' and r['shop']=='S1' for r in rows),
                      'expected dense T1/S1 baseline')
                log('sql',count=len(rows),stats=stats)
                samples = [page(cl,'first',rows,stats,50)[1] for _ in range(3)]
                log('first_screen',samples=3,median_ms=median(s['ms'] for s in samples),
                    body_bytes=[s['bytes'] for s in samples])
                seen = set()
                cursor = None
                digest = hashlib.sha256()
                for offset in range(0,len(rows),200):
                    result,_ = page(cl,'all',rows,stats,200,offset,cursor)
                    cursor = result['next_before']
                    for ticket in result['tickets']:
                        tid = ticket['id']
                        check(tid not in seen,'duplicate id')
                        seen.add(tid)
                        digest.update((str(tid)+'\n').encode())
                check(cursor is None and seen=={r['id'] for r in rows},'coverage')
                log('traversal',pages=180,verified=len(seen),duplicates=0,missing=0,
                    ordered_id_sha256=digest.hexdigest())
                page(cl,'limit_one',rows,stats,1)
                page(cl,'past_last',rows,stats,200,len(rows),rows[-1]['id'])
                page(cl,'upper_bound',rows,stats,200,0,2**63-1)
                for filters in FILTERS:
                    expected = [r for r in rows if matches(r,'clerk',**filters)]
                    first,_ = page(cl,'filtered',expected,stats,17,**filters)
                    if len(expected)>17:
                        page(cl,'filtered_next',expected,stats,17,17,first['next_before'],**filters)
                for params in BAD:
                    code,_ = cl.request(ENDPOINT+'?'+urlencode(params),raw=True,allowed=range(100,600))
                    log('invalid',params=params,http=code)
                    check(code in (400,422),'bad parameter accepted '+str(params))
            for user in ('clerk2','other'):
                with login(user) as outsider:
                    foreign = reference(user)
                    check(foreign==[],'unexpected records in other scope')
                    page(outsider,user,foreign,Counter(),50)
                    page(outsider,user,foreign,Counter(),50,before=rows[0]['id'],q='D20000X20000')
            log('complete',verified=len(rows),invalid=len(BAD),filters=len(FILTERS))
            print('verified',len(rows),'tickets, 180 pages, first screen median ms',
                  median(s['ms'] for s in samples),'bytes',samples[0]['bytes'])
        except Exception as exc:
            log('failed',exception=type(exc).__name__)
            raise


if __name__=='__main__':
    if importlib.util.find_spec('psycopg') is None:
        venv = ROOT/'work/phase3/venv/Scripts/python.exe'
        check(venv.is_file() and venv.resolve()!=Path(sys.executable).resolve(),'existing project venv required')
        sys.exit(subprocess.call([str(venv),'-X','utf8','-B',str(Path(__file__).resolve()),*sys.argv[1:]]))
    run(int(sys.argv[1]),Path(sys.argv[2]))
