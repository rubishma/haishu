"""Bounded SQL, replay and CPU probe. No business writes. Optional HTTP logins create sessions."""
import argparse
import json
import re
import sys
import time
from pathlib import Path
from statistics import median

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from haishu.web import db, service, staging, tasks
from http_accept import Client, check


def timed(fn):
    start = time.perf_counter()
    value = fn()
    return round((time.perf_counter() - start) * 1000, 3), value


def sql_probe(home):
    with db.connect(False, home) as c:
        c.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
        user = c.execute("SELECT tenant,shop FROM members WHERE name='clerk'").fetchone()
        scope = service.scope(user)

        def baseline():
            return c.execute("""SELECT id,account,invoice,as_of,created,status,parent_id,
                    payload->'summary' AS summary,payload->'issues' AS issues,payload->'blocked' AS blocked,
                    payload->>'version' AS version,payload->'revision' AS revision
                    FROM imports WHERE tenant=%s AND shop=%s ORDER BY id DESC LIMIT 6""", scope).fetchall()

        def projected():
            return service.summaries(c, user, limit=6)

        def cursor():
            return service.history(c, user, before=source[0]['id'], limit=2)

        samples = {'baseline': [], 'projected': [], 'cursor': []}
        for round_no in range(3):
            values = {}
            for fn in ((baseline, projected) if round_no % 2 == 0 else (projected, baseline)):
                elapsed, values[fn.__name__] = timed(fn)
                samples[fn.__name__].append(elapsed)
            source = values['baseline']
            rows = values['projected']
            check(source and source == [{k: v for k, v in row.items() if k != 'large'} for row in rows],
                  'missing or inconsistent projection')
            elapsed, page = timed(cursor)
            samples['cursor'].append(elapsed)
            check(page['batches'] == rows[1:3] and page['next_before'] ==
                  (rows[2]['id'] if len(rows) > 3 else None), 'history cursor gap')
        print(json.dumps(dict(scope=list(scope), batches=len(source), samples_ms=samples,
                              median_ms={k: median(v) for k, v in samples.items()})), flush=True)

        # Only an exact successful regular upload with immutable documents is eligible.
        job = c.execute("""SELECT t.tenant,t.shop,t.kind,t.signature,t.batch_id,
                    jsonb_build_object('_rules',t.payload->>'_rules') AS payload,
                    i.as_of,i.fingerprint,i.payload->>'input_fingerprint' AS original,
                    i.payload->'summary' AS summary
                FROM tasks t JOIN imports i ON (i.tenant,i.shop,i.id)=(t.tenant,t.shop,t.batch_id)
                JOIN import_briefs p ON p.batch_id=i.id
                WHERE t.tenant=%s AND t.shop=%s AND t.kind='preview' AND t.status='done'
                AND i.status='active' AND NOT p.large AND t.payload->>'_rules'=%s
                AND EXISTS(SELECT 1 FROM documents d WHERE d.batch_id=i.id)
                ORDER BY t.id DESC LIMIT 1""", (*scope, tasks.RULE_STAMP)).fetchone()
        if not job:
            print(json.dumps({'stage': 'skipped, no current active ordinary preview task'}))
            return
        bid = job['batch_id']
        size = c.execute("SELECT sum(octet_length(raw)) n FROM documents WHERE batch_id=%s",
                         (bid,)).fetchone()['n']
        check(0 < size <= staging.TOTAL_LIMIT, 'out-of-scope fixture size')
        raw = {r['name']: bytes(r['raw']) for r in
               c.execute('SELECT name,raw FROM documents WHERE batch_id=%s', (bid,))}
        replay_ms, hit = timed(lambda: tasks.completed_preview(c, job))
        check(hit and hit['id'] == bid, 'exact replay lookup missed')
        audits = c.execute("""SELECT count(*) n FROM audit WHERE tenant=%s AND shop=%s
                              AND batch_id=%s AND action='replay'
                              AND detail LIKE '原件、时点和规则%%'""", (*scope, bid)).fetchone()['n']
        compact = c.execute('''SELECT count(*) AS receipts, max(pg_column_size(payload)) bytes
                    FROM tasks WHERE tenant=%s AND shop=%s AND batch_id=%s AND kind='preview'
                    AND status='done' AND payload ? 'reused' AND NOT (payload ? 'files')''',
                    (*scope,bid)).fetchone()
        cpu = time.process_time()
        stage_ms, data = timed(lambda: staging.stage(raw, job['as_of'].isoformat()))
        cpu_ms = round((time.process_time() - cpu) * 1000, 3)
        check(data['summary'] == job['summary'] and
              data['fingerprint'] == (job['original'] or job['fingerprint']), 'source drift')
        print(json.dumps(dict(batch=bid, raw_bytes=size, stage_wall_ms=stage_ms, stage_cpu_ms=cpu_ms,
                              lookup_ms=replay_ms, hit=hit['id'], replay_events=audits, compact=compact)), flush=True)


def verify_http(home, port):
    anon = Client(port)
    check(anon.get('/health')['instance'] == home.name, 'wrong instance')
    anon.request('/api/history', allowed=(401, 403))
    passwords = json.loads((home / 'accounts.json').read_text(encoding='utf-8'))
    visible = set()
    for name in ('clerk', 'clerk2', 'other'):
        user = Client(port).login(name, passwords[name])
        try:
            user.request('/api/history?limit=0', allowed=(400, 422))
            user.request('/api/history?before=-1', allowed=(400, 422))
            user.request('/api/history?limit=201', allowed=(400, 422))
            expected = user.get('/api/desk')['batches']
            check(len(expected) <= 100, 'dedicated small fixture required')
            all_rows, before, timings = [], None, []
            for _ in range(51):
                url = '/api/history?limit=2' + (f'&before={before}' if before else '')
                elapsed, page = timed(lambda: user.get(url))
                timings.append(elapsed)
                all_rows.extend(page['batches'])
                before = page['next_before']
                if before is None:
                    break
                check(len(page['batches']) == 2 and before == all_rows[-1]['id'], 'cursor gap')
            ids = {r['id'] for r in all_rows}
            check(before is None and len(ids) == len(all_rows) and all_rows == expected, 'desk/history differ')
            check(not ids.intersection(visible), 'tenant or store leak')
            visible.update(ids)
            print(json.dumps(dict(actor=name, rows=len(all_rows), pages=len(timings), page_ms=timings)))
        finally:
            user.post('/api/logout', {})


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('instance')
    parser.add_argument('--history-port', type=int)
    args = parser.parse_args()
    check(re.fullmatch('qa[a-zA-Z0-9]+', args.instance), 'dedicated qa* instance required')
    home = ROOT / 'runs' / args.instance
    sql_probe(home)
    if args.history_port is not None:
        verify_http(home, args.history_port)
