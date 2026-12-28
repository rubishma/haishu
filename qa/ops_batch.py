"""Read the 20k exception fixture serially. Keep transfer and client JSON decoding separate."""
import json
from pathlib import Path
from time import perf_counter
from http_accept import check, Client

def sample(cl, path, n, job):
    start = perf_counter()
    code, data = cl.request(path, raw=True)
    received = perf_counter()
    result = json.loads(data)
    parsed = perf_counter()
    rows = result['tables']['invoice']
    check(len(rows) == n and result['active'], 'incomplete batch')
    if n == 1:
        check(result['evidence_parcel'] == job['parcel'] and
              [rows[0]['_row']] == job['source_rows'], 'wrong parcel')
    else:
        check(len(result['tickets']) == n and
              {r['_row'] for r in rows} == set(range(2, n+2)), 'missing row')
        check([result['summary'][key] for key in
               ('raw_cents','due_cents','short_cents','excess_cents')] ==
              [12000000,12000000,10000,10000], 'amounts')
    print(json.dumps(dict(route=path,http=code,rows=n,bytes=len(data),
                          ms=round((received-start)*1000,3),
                          decode_ms=round((parsed-received)*1000,3))),flush=True)

if __name__=='__main__':
    inst = 'qadense01'
    client = Client(8897)
    check(client.get('/health')['instance']==inst, 'isolated only')
    keys = json.loads((Path(__file__).resolve().parents[1]/'runs'/inst/'accounts.json').read_bytes())
    client.login('clerk', keys['clerk'])
    try:
        page = client.get('/api/desk/page?limit=1')
        job = page['tickets'][0]
        check(page['total']==36000 and job['invoice'].startswith('D20000X20000'), 'fixture')
        url = '/api/batches/'+str(job['batch_id'])
        for _ in range(3):
            sample(client, url, 20000, job)
            sample(client, url+'?ticket='+str(job['id']), 1, job)
    finally:
        client.post('/api/logout',{})
