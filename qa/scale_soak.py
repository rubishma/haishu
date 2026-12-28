"""One local QA account, independent sessions. No writes except login/logout."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import json
import math
from pathlib import Path
import re
import sys
import threading
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from benchmark6 import sample
from http_accept import Client, check
from haishu.web import db

CLIENTS = 20
DURATION = 90
REST = 1.5
PAGE = 10
clock = time.perf_counter


def cpu(a, b):
    elapsed = b[1] - a[1]
    return round(100 * (1 - (b[0] - a[0]) / elapsed), 2) if elapsed > 0 else None


def stats(rows):
    times = sorted(r['ms'] for r in rows)
    n = len(rows)
    failed = sum(not r['ok'] for r in rows)

    def quantile(fraction):
        return times[math.ceil(n * fraction) - 1] if n else None

    return dict(requests=n, errors=failed, error_rate=round(failed/n, 6) if n else None,
                http_errors=sum(r['code'] != 200 for r in rows),
                wrong_content=sum(r['code'] == 200 and not r['ok'] for r in rows),
                correct_under_1s=sum(r['ok'] and r['ms'] < 1000 for r in rows),
                p50_ms=quantile(.5), p95_ms=quantile(.95), max_ms=quantile(1))


def references(home):
    with db.connect(False, home) as c:
        c.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
        user = c.execute("SELECT tenant,shop FROM members WHERE name='clerk'").fetchone()
        scope = user['tenant'], user['shop']
        history = c.execute("""SELECT i.id,i.account,i.invoice,i.status,i.parent_id,
                                  p.large,p.summary,p.blocked,p.revision,p.version,p.issues
                               FROM imports i JOIN import_briefs p ON p.batch_id=i.id
                               WHERE i.tenant=%s AND i.shop=%s ORDER BY i.id DESC LIMIT %s""",
                            (*scope, PAGE+1)).fetchall()
        # Preselect the 10k fixture (52k USD). Never fetch a million-row batch.
        batch = c.execute("""WITH small AS MATERIALIZED (
                                 SELECT i.id FROM imports i JOIN import_briefs p ON p.batch_id=i.id
                                 WHERE i.tenant=%s AND i.shop=%s AND i.status='active' AND p.large
                                 AND p.summary->>'raw_cents'='5200000')
                             SELECT i.id FROM small s JOIN imports i ON i.id=s.id
                             WHERE i.payload->'counts'->>'invoice'='10000'
                             ORDER BY i.id LIMIT 1""", scope).fetchone()
        check(batch, 'need an active 10k scale batch')
        row = c.execute("""SELECT id,batch_id,tenant,shop,account,invoice,version,status,
                                  confirmed_cents,applied_cents,outstanding_cents,spec
                           FROM job_view WHERE tenant=%s AND shop=%s AND batch_id=%s
                           ORDER BY id LIMIT 1""", (*scope, batch['id'])).fetchone()
        check(row, 'missing 10k ticket')
        spec = row.pop('spec')
        row.update({k:spec[k] for k in ('key','code','fee','parcel','cap_cents','lines')})
    cursor = history[PAGE-1]['id'] if len(history) > PAGE else None
    return history[:PAGE], cursor, row


def matches(actual, expected):
    return isinstance(actual, dict) and all(k in actual and actual[k] == v for k,v in expected.items())


def run(instance, port, stream):
    def log(phase, **data):
        stream.write(json.dumps(dict(utc=datetime.now(timezone.utc).isoformat(), phase=phase, **data),
                                ensure_ascii=False, allow_nan=False) + '\n')
        stream.flush()

    home = ROOT / 'runs' / instance
    check(json.loads((home/'http.json').read_text())['url'] == f'http://127.0.0.1:{port}', 'wrong port')
    check(Client(port).get('/health')['instance'] == instance, 'wrong QA instance')
    expected, cursor, ticket = references(home)
    paths = dict(history=f'/api/history?limit={PAGE}', detail=f"/api/tickets/{ticket['id']}")
    log('setup', instance=instance, port=port, paths=paths, sessions=CLIENTS, accounts=1,
        target_s=DURATION, rest_s=REST, batch=ticket['batch_id'], ticket=ticket['id'],
        history_ids=[r['id'] for r in expected], next_before=cursor,
        percentiles='nearest rank over all attempts including errors',
        timing='HTTP connection through response decoding, excluding barrier and assertion')

    def valid(route, reply):
        if route == 'detail':
            return matches(reply.get('ticket'), ticket)
        batches = reply.get('batches', [])
        return ('next_before' in reply and reply['next_before'] == cursor and len(batches) == len(expected)
                and all(matches(a,b) for a,b in zip(batches,expected)))

    def request(index):
        start = clock()
        code, elapsed, problem = 0, None, None
        try:
            barrier.wait(timeout=10)
            start = clock()
            code, body = clients[index].request(paths[route], allowed=range(100,600))
            elapsed = (clock()-start)*1000
            if code != 200:
                problem = 'http'
            elif not isinstance(body, dict) or not valid(route, body):
                problem = 'content'
        except Exception as exc:
            problem = type(exc).__name__
        if elapsed is None:
            elapsed = (clock()-start)*1000
        return dict(index=index, offset_ms=round((start-origin)*1000,3), ms=round(elapsed,3),
                    code=code, ok=problem is None, error=problem)

    clients, records = [], []
    logout_errors = 0
    try:
        pw = json.loads((home/'accounts.json').read_text(encoding='utf-8'))['clerk']
        for _ in range(CLIENTS):
            clients.append(Client(port).login('clerk', pw))
        check(len({tuple(sorted(client.cookies.items())) for client in clients}) == CLIENTS,
              'sessions not independent')
        log('ready', sessions=len(clients))
        with ThreadPoolExecutor(max_workers=CLIENTS) as pool:
            origin = clock()
            initial = sample()
            wave = 0
            while clock()-origin < DURATION:
                wave += 1
                route = 'history' if wave % 2 else 'detail'
                barrier = threading.Barrier(CLIENTS)
                start = clock()
                before = sample()
                rows = list(pool.map(request, range(CLIENTS)))
                after = sample()
                wall = clock() - start
                records.extend((route,row) for row in rows)
                for row in rows:
                    log('request', wave=wave, route=route, **row)
                log('wave', wave=wave, route=route, wall_ms=round(wall*1000,3),
                    host_cpu_pct=cpu(before,after), free_mib=[before[2],after[2]], **stats(rows))
                remaining = DURATION - (clock()-origin)
                if remaining > 0:
                    time.sleep(min(REST, remaining))
            final = sample()
            duration = round(clock()-origin, 3)
    except Exception as exc:
        log('failure', error=type(exc).__name__, recorded=len(records))
        raise
    finally:
        for client in clients:
            try:
                client.post('/api/logout', {})
            except Exception:
                logout_errors += 1
        log('logout', sessions=len(clients), errors=logout_errors)
    per_route = {k:stats([r for name,r in records if k == name]) for k in paths}
    result = dict(waves=wave, elapsed_s=duration, host_cpu_pct=cpu(initial,final),
                  free_mib=[initial[2],final[2]], routes=per_route, logout_errors=logout_errors,
                  **stats([r for _,r in records]))
    passed = (not logout_errors and not result['errors'] and all(v['requests'] for v in per_route.values())
              and result['requests'] == wave * CLIENTS)
    log('summary', ok=passed, **result)
    print(json.dumps(dict(ok=passed, **result)))
    return 0 if passed else 1


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('instance')
    parser.add_argument('port', type=int)
    parser.add_argument('out', type=Path)
    args = parser.parse_args()
    check(re.fullmatch('qasize[a-zA-Z0-9]*', args.instance) and 1 <= args.port <= 65535,
          'isolated qasize instance required')
    check(args.out.suffix == '.jsonl', 'new JSONL file required')
    with args.out.open('x', encoding='utf-8') as output:
        sys.exit(run(args.instance, args.port, output))
