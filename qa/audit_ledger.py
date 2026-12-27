"""Additional accounting checks. Run against a dedicated fresh qa* copy via loopback."""
import concurrent.futures
import json
from pathlib import Path
import re
import sys
import threading
import uuid

from http_accept import Client, check

ROOT = Path(__file__).resolve().parents[1]


def main(instance, port):
    check(re.fullmatch('qa[a-zA-Z0-9]+', instance), 'dedicated instance required')
    home = ROOT / 'runs' / instance
    url = f'http://127.0.0.1:{port}'
    check(json.loads((home / 'http.json').read_text())['url'] == url, 'wrong instance port')
    check(Client(port).get('/health')['instance'] == instance, 'wrong instance')
    keys = json.loads((home / 'accounts.json').read_text(encoding='utf-8'))
    clerk, boss, f1, f2 = [Client(port).login(n, keys[n]) for n in ('clerk', 'manager', 'finance1', 'finance2')]
    check(not clerk.get('/api/desk')['batches'], 'fresh QA database required')
    sample = ROOT / 'outputs' / '第一阶段_v1.0_20261226' / '复现' / '单据'
    files = {p.name: p.read_text(encoding='utf-8-sig').replace('INV11', 'AUDIT99')
             for p in sample.glob('*.csv') if p.name != 'alternative.csv'}
    files['credits.csv'] = files['credits.csv'].replace('-4.00', '-3.99').replace('-2.00', '-2.01')

    def load(data, day):
        b = clerk.post('/api/preview', {'as_of': '2026-12-' + str(day)}, files=data, form=True)
        check(not b['blocked'] and b['summary']['delta_cents'] == 600, 'input error')
        return b

    def publish(b):
        return boss.request(f"/api/batches/{b['id']}/publish", {'note': 'QA reconciliation'},
                            allowed=(200, 409))[0]

    original = load(files, 18)
    check(publish(original) == 200, 'initial publish')
    route = '/api/tickets/' + str(clerk.get('/api/desk')['tickets'][0]['id'])

    def read():
        return clerk.get(route)

    def write(client, op, **fields):
        client.post(route + '/' + op, dict(version=read()['ticket']['version'], **fields))

    def verify(applied, state):
        d = read()
        t = d['ticket']
        live = sum(a['amount_cents'] for a in d['allocations'] if not a['reversed'])
        expected = (600, applied, 600 - applied, state)
        observed = tuple(t[k] for k in ('confirmed_cents', 'applied_cents', 'outstanding_cents', 'status'))
        print('USD cents', observed, 'live', live, 'version', t['version'], 'events', len(d['events']))
        check(observed == expected and live == applied, 'ledger differs')

    def race(op, **fields):
        gate = threading.Barrier(2)
        body = dict(version=read()['ticket']['version'], **fields)
        tokens = [str(uuid.uuid4()), str(uuid.uuid4())]
        clients = [f1, f2]
        path = route + '/' + op

        def request(i):
            return clients[i].request(path, body, key=tokens[i], allowed=(200, 409), gate=gate)[0]

        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            statuses = list(pool.map(request, [0, 1]))
        print(op, statuses)
        check(sorted(statuses) == [200, 409], 'wrong race outcome')
        i = statuses.index(200)
        before = read()
        clients[i].post(path, body, key=tokens[i])
        check(read() == before, 'race replay mutated state')

    write(clerk, 'claim')
    write(clerk, 'submit', note='仓库无补发')
    write(boss, 'approve', receipt='ACK6')
    verify(0, 'approved')
    write(f1, 'apply', credit='DEC-07')
    verify(399, 'partial')
    race('apply', credit='DEC-08')
    verify(600, 'closed')
    first = next(a for a in read()['allocations'] if a['credit'] == 'DEC-07')
    race('reverse', allocation_id=first['id'], note='撤销首笔 3.99')
    verify(201, 'partial')
    frozen = read()
    check(len(frozen['allocations']) == 2, 'missing reversal history')
    f2.request(route + '/apply', dict(version=frozen['ticket']['version'], credit='DEC-07'), allowed=(409,))
    check(read() == frozen, 'reuse mutated ledger')
    failures = []
    for i, (old, new) in enumerate([('STD', 'EXPRESS'), ('W1', 'W9'), ('2026-11-01', '2026-11-02')], 19):
        before = read()
        b = load({k: v.replace(old, new) for k, v in files.items()}, i)
        code = publish(b)
        after = read()
        print('switch', old, new, 'HTTP', code, 'old/new batch', before['ticket']['batch_id'],
              after['ticket']['batch_id'], 'unchanged', before == after)
        if code != 409 or before != after:
            failures.append(old)
    current = clerk.get('/api/batches/' + str(read()['ticket']['batch_id']))
    current_files = {k: v.replace('W1', current['tables']['parcels'][0]['warehouse'])
                      .replace('STD', current['tables']['parcels'][0]['service']) for k, v in files.items()}
    a, b = [load(current_files, day) for day in (22, 23)]
    check(publish(a) == 200, 'stable carry denied')
    verify(201, 'partial')
    check(clerk.get('/api/batches/' + str(original['id']))['status'] == 'history', 'missing history')
    check(publish(b) == 409, 'stale preview published')
    refreshed = load(current_files, 23)
    check(load(current_files, 23)['id'] == refreshed['id'], 'duplicate fresh preview')
    code = publish(refreshed)
    print('fresh upload after stale rejection', 'expected parent', a['id'], 'actual', refreshed['parent_id'],
          'old/fresh id', b['id'], refreshed['id'], 'HTTP', code)
    if code != 200 or refreshed['parent_id'] != a['id']:
        failures.append('stale')
    check(publish(b) == 409, 'old preview no longer protected')
    check(load(current_files, 23)['id'] == refreshed['id'], 'duplicate after publication')
    check(publish(load(current_files, 24)) == 200, 'later stable carry failed')
    old_replay = load(current_files, 23)
    if old_replay['id'] != refreshed['id'] or old_replay['status'] != 'history':
        failures.append('history-replay')
    verify(201, 'partial')
    check(not failures, 'failed cases ' + str(failures))


if __name__ == '__main__':
    main(sys.argv[1], int(sys.argv[2]))
