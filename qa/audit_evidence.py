"""Offline recheck of phase 5 --edge raw outputs and local synthetic backup. No app imports."""
import hashlib
import json
from pathlib import Path
import re
import sys
from zipfile import ZipFile

def check(value, reason):
    if not value:
        raise ValueError(reason)

def lines(path):
    return [json.loads(x) for x in path.read_text(encoding='utf8').splitlines()]

def sha(data):
    return hashlib.sha256(data).hexdigest()

def audit(root, run):
    check(re.fullmatch('[0-9a-f]{8}', run), 'run id')
    log = root/'work'/'phase5'/run
    runs = root/'runs'
    steps = lines(log/'steps.jsonl')
    check(len(steps)==83 and steps[-1]['complete'], 'incomplete')
    for a,b in zip(steps[:-1:2],steps[1:-1:2]):
        check(a['start']==b['end'] and b['code']==0 and a['time']<=b['time'], 'command mismatch')
    records = lines(log/'comparison'/'outcomes.jsonl')
    check(len(records)==len({(r['id'],r['mode']) for r in records})==60, 'missing scenario')
    check(len({r['id'] for r in records})==30, 'scenario overlap')
    for r in records:
        d = r['result']['draft']
        check(d['verdict']==r['expected'] and d['open_cents']==r['expected_open'], 'draft')
    faults = lines(runs/('qaf'+run)/'faults.jsonl')
    for i,p in enumerate(('claim','read','calculated','publishing','before_commit','after_commit')):
        f,g = faults[2*i:2*i+2]
        check(f['point']==p and f['exit']==71 and f['invoice']==g['invoice'], 'crash')
        check(f['publishes']==f['active']==f['jobs']==int(i==5), 'half publish')
        check(g['point']=='recovered' and g['batches']==g['publishes']==g['active']==g['jobs']==1, 'recovery')
        check((g['raw'],g['due'],g['cap'])==(2000,1400,600), 'recovered amounts')
    check([(x['attempts'],x['status']) for x in faults[12:]]==
          [(1,'retry'),(2,'retry'),(3,'failed'),(1,'done')], 'timeout')
    result = json.loads((runs/('qar'+run)/'restore-result.json').read_text(encoding='utf8'))
    file, = (runs/'backups').glob('qas'+run+'-*.hsb')
    check(file.stem.endswith(sha(file.read_bytes())), 'backup hash')
    with ZipFile(file) as z:
        original = json.loads(z.read('manifest.json'))['report']
        check(result['ok'] and not result['differences'] and all(result[k]==v for k,v in original.items()), 'restored fields')
        tables = {}
        expected = 13 if 'large_uploads' in result['counts'] else 11
        check(len(result['hashes'])==expected, 'business table count')
        if expected==13:
            check(result['counts']['large_uploads']==result['counts']['large_parts']==0,'legacy fixture scope')
        for k,d in result['hashes'].items():
            raw = z.read(k+'.copy')
            check(sha(raw)==d and len(raw.splitlines())==result['counts'][k], k)
            tables[k] = [v.split('\t') for v in raw.decode().splitlines()]
    files = {(str(a['batch_id']),a['name']):a['sha256'] for a in result['attachments']}
    check(len(files)==82 and files=={(b,n):sha(bytes.fromhex(x[3:])) for b,n,x in tables['documents']}, 'original bytes')
    last = tables['audit'][-1]
    event, = result['last_event']
    check([str(event[k]) for k in ('id','tenant','shop','actor','action')]==last[:5], 'last event')
    active = {b[0] for b in tables['imports'] if b[7]=='active'}
    check({int(j[0]) for j in tables['jobs'] if j[5] in active}=={r['id'] for r in result['active_jobs']}, 'jobs')
    # Rebuild each obligation from its receipt, then subtract only live allocations.
    undo, = tables['reversals']
    balances = {}
    for receipt in tables['acknowledgments']:
        key = tuple(receipt[1:4])
        related = [r for r in tables['allocations'] if r[1]==receipt[0]]
        check(all(tuple(r[2:5])==key for r in related), 'allocation scope')
        check({(r[5],int(r[7])) for r in related}=={('DEC-07',400),('DEC-08',200)}, 'credit values')
        paid = sum(int(r[7]) for r in related if r[0]!=undo[0])
        approved = int(receipt[8])
        balances[key] = (approved,paid,approved-paid)
    check(balances=={('T1','S1','AC1'):(600,400,200),('T1','S2','AC1'):(600,600,0)}, 'independent balances')
    check(balances=={(r['tenant'],r['shop'],r['account']):(r['confirmed'],r['applied'],r['outstanding'])
                     for r in result['balances'] if r['currency']=='USD'}, 'restore balances')
    links = {r[3]:r for r in tables['sync_links']}
    check(len(links)==len(tables['mock_sheet'])==2,'associations')
    for row in tables['mock_sheet']:
        link = links[row[0]]
        check(link[:2]==row[1:3] and link[4:6]==row[3:5] and link[6]=='linked','link mismatch')
        fields = json.loads(row[5])
        if fields['state']=='partial':
            check(row[6]=='仓库已复核，待补下一笔抵扣凭据。' and fields['open']==200,'manual note')
    check(sum(bool(r[6]) for r in tables['mock_sheet'])==1,'manual columns')
    return dict(run=run,commands=41,unique_cases=30,fault_points=6,backup_sha256=sha(file.read_bytes()),
                tables=result['counts'],attachments=len(files),active_jobs=len(result['active_jobs']),
                last_action=event['action'],restore_ms=result['elapsed_ms'],cents_by_shop={k[1]:v for k,v in balances.items()})

if __name__=='__main__':
    print(json.dumps(audit(Path(sys.argv[1]),sys.argv[2]),ensure_ascii=False))
