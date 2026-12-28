"""Isolated tenant and publication contract, using only loopback HTTP and read-only SQL."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import hashlib
import http.client
import json
from pathlib import Path
import re
import sys
import tempfile
import threading
import uuid

from http_accept import Client, check
from scale_data import generate

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from haishu.web import db


def run(instance, port, output):
    home = ROOT / 'runs' / instance
    check(json.loads((home/'http.json').read_text())['url'] == f'http://127.0.0.1:{port}', 'port mismatch')
    check(Client(port).get('/health')['instance'] == instance, 'wrong service')
    keys = json.loads((home/'accounts.json').read_text(encoding='utf-8'))
    users = {'anonymous': Client(port)}
    lock = threading.Lock()

    def log(event, **values):
        with lock:
            print(json.dumps(dict(utc=datetime.now(timezone.utc).isoformat(), event=event, **values),
                             ensure_ascii=False), file=output, flush=True)

    def call(actor, path, body=None, status=200, key=None, csrf=True, raw=False, gate=None):
        user = users[actor]
        headers = {'Origin': f'http://127.0.0.1:{port}',
                   'Cookie': '; '.join(f'{k}={v}' for k,v in user.cookies.items())}
        if body is not None:
            headers['Idempotency-Key'] = key or str(uuid.uuid4())
            if csrf:
                headers['X-CSRF'] = user.csrf
            if isinstance(body, bytes):
                headers['Content-Type'] = 'application/octet-stream'
            else:
                body = json.dumps(body).encode()
                headers['Content-Type'] = 'application/json'
        con = http.client.HTTPConnection('127.0.0.1', port, timeout=25)
        try:
            if gate:
                con.connect()
                gate.wait(timeout=8)
            con.request('GET' if body is None else 'POST', path, body, headers)
            response = con.getresponse()
            code, content = response.status, response.read()
        finally:
            con.close()
        log('request', actor=actor, path=path, expected=status, code=code, size=len(content))
        check(code in (status if isinstance(status, list) else [status]), f'{actor} {path} HTTP {code}')
        if code >= 400:
            check(b'SC125-' not in content and b'L0000001' not in content, 'error leaked source')
        if gate:
            return code
        return content if raw else json.loads(content)

    def counts(expected):
        with db.connect(False, home) as c:
            c.execute('SET TRANSACTION READ ONLY')
            state = c.execute("""SELECT (SELECT count(*) FROM imports) batches,
                (SELECT count(*) FROM imports WHERE status='active') active,
                (SELECT count(*) FROM jobs) jobs,
                (SELECT count(*) FROM audit WHERE action='create') created,
                (SELECT count(*) FROM audit WHERE action='publish') published,
                (SELECT count(*) FROM import_briefs) briefs""").fetchone()
        log('ledger', actual=state, expected=expected)
        check(tuple(state.values()) == expected, 'partial publication or duplicate event')

    def create(files, key=None):
        spec = dict(as_of='2026-12-18',files={n:dict(bytes=len(v),parts=[hashlib.sha256(v).hexdigest()])
                                            for n,v in files.items()})
        uid = call('clerk','/api/large',spec,key=key)['id']
        return f'/api/large/{uid}', spec

    try:
        log('plan', instance=instance, port=port, seed=43217, rows=125,
            raw_cents=65000, due_cents=65000, directional_cents=[100,100],
            failed_finish='no imports/jobs', publish='one 200, one 409 and two jobs')
        counts((0,0,0,0,0,0))
        for who in ('clerk','clerk2','other','manager','auditor','finance1'):
            users[who] = Client(port).login(who, keys[who])
        with tempfile.TemporaryDirectory(dir=home) as tmp:
            generate(Path(tmp),125,43217)
            files = {p.name:p.read_bytes() for p in Path(tmp).glob('*.csv')}
        path, spec = create(files,'scope-start')
        log('inputs', manifest=spec)
        check(create(files,'scope-start')[0] == path, 'start replay')
        call('clerk','/api/large',dict(spec,as_of='2026-12-19'),409,key='scope-start')
        call('clerk','/api/large',spec,403,csrf=False)
        for who in ('finance1','auditor'):
            call(who,'/api/large',spec,403)
        part = path+'/parts/controls.csv/0'
        control = files['controls.csv']
        for who, code in [('anonymous',401),('manager',404),('clerk2',404),('other',404),
                          ('auditor',403),('finance1',403)]:
            call(who,path,status=code)
            call(who,part,control,code)
            call(who,path+'/finish',{},code)
        check(not any(call('clerk',path)['received'].values()), 'unauthorized part persisted')
        call('clerk',part,control,403,csrf=False)
        call('clerk',part,control,key='scope-part')
        call('clerk',part,control,key='scope-part')
        call('clerk',part,control)
        invalid = control.replace(b',650.00,',b',650.01,')
        check(invalid != control, 'control fixture')
        call('clerk',part,invalid,409,key='scope-part')
        call('clerk',part,invalid,422)
        call('clerk',path+'/parts/items.csv/0',files['items.csv'],409,key='scope-part')
        call('clerk',path+'/finish',{},409,key='scope-finish')
        state = call('clerk',path)
        check(state['batch_id'] is None and state['received']['controls.csv']==[0]
              and sum(map(len,state['received'].values()))==1, 'incomplete finish persisted')
        counts((0,0,0,0,0,0))
        bad_files = dict(files, **{'controls.csv':invalid})
        bad, _ = create(bad_files)
        for name, data in bad_files.items():
            call('clerk',f'{bad}/parts/{name}/0',data)
        call('clerk',bad+'/finish',{},422)
        check(call('clerk',bad)['batch_id'] is None, 'invalid complete batch became visible')
        counts((0,0,0,0,0,0))
        for name,data in files.items():
            if name != 'controls.csv':
                call('clerk',f'{path}/parts/{name}/0',data)
        bid = call('clerk',path+'/finish',{},key='scope-finish')['id']
        check(call('clerk',path+'/finish',{})['id']==bid, 'duplicate finish')
        batch = f'/api/batches/{bid}'
        pub = batch+'/publish'
        original = batch+'/files/invoice.csv'
        check(call('clerk',original,raw=True)==files['invoice.csv'], 'source differs')
        for who in ('clerk2','other'):
            call(who,pub,{},404)
            call(who,original,status=404)
            call(who,batch,status=404)
        call('auditor',pub,{},403)
        call('clerk',pub,{},409,key='scope-part')
        call('clerk',batch+'/export',status=409)
        counts((1,0,0,0,0,1))
        barrier = threading.Barrier(2)

        def race(who):
            return call(who,pub,{},[200,409],key='scope-publish-'+who,gate=barrier)

        actors = ['clerk','manager']
        with ThreadPoolExecutor(max_workers=2) as pool:
            codes = list(pool.map(race,actors))
        log('race', codes=codes)
        check(sorted(codes)==[200,409], 'concurrent publish')
        winner = actors[codes.index(200)]
        call(winner,pub,{},key='scope-publish-'+winner)
        call(winner,pub,dict(note='changed'),409,key='scope-publish-'+winner)
        counts((1,1,2,2,1,1))
        desk = call('clerk','/api/desk')
        total = desk['batches'][0]['summary']
        check([total[k] for k in ('raw_cents','due_cents','excess_cents','short_cents')]
              == [65000,65000,100,100], 'wrong summary')
        check(sorted(t['code'] for t in desk['tickets'])==['EXCESS','SHORT'], 'direction lost')
        tid = desk['tickets'][0]['id']
        def verify_ticket(t):
            view=call('auditor',f"{batch}?ticket={t['id']}")
            check(view['evidence_parcel']==t['parcel'] and
                  {r['parcel'] for r in view['tables']['invoice']}=={t['parcel']},'evidence mixed')
            call('clerk',f"/api/tickets/{t['id']}/assist")
        with ThreadPoolExecutor(max_workers=4) as pool:
            list(pool.map(verify_ticket,desk['tickets']*4))
        for who in ('clerk2','other'):
            check(call(who,'/api/history')['batches']==[], 'history leak')
            for route in (path,original,batch+'/export',f'{batch}?ticket={tid}',f'/api/tickets/{tid}'):
                call(who,route,status=404)
        check(call('auditor',original,raw=True)==files['invoice.csv'], 'same-shop original')
        stale=Client(port).login('clerk',keys['clerk'])
        cookie=stale.cookies.copy()
        stale.post('/api/logout',{})
        stale.cookies=cookie
        for route in ('/api/history',f'{batch}?ticket={tid}',f'/api/tickets/{tid}/assist'):
            stale.request(route,allowed=[401])
        log('verified', batch=bid, summary=total,revoked=3)
    finally:
        for who, client in users.items():
            if who != 'anonymous':
                client.post('/api/logout', {})


if __name__ == '__main__':
    name, port, filename = sys.argv[1:]
    check(re.fullmatch('qascope[0-9]+',name) and Path(filename).suffix=='.jsonl', 'dedicated fixture only')
    with Path(filename).open('x',encoding='utf-8') as out:
        try:
            run(name,int(port),out)
        except Exception as exc:
            print(json.dumps(dict(event='failed',type=type(exc).__name__)),file=out)
            raise
        print(json.dumps(dict(event='complete')),file=out)
