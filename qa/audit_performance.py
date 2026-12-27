"""Recompute counts and latencies from raw logs. Use only the current offline synthetic run."""
import hashlib
import json
import statistics
import sys
from pathlib import Path

def require(value, message):
    if not value:
        raise ValueError(message)

def inspect_run(root, label, reference):
    raw = (root/(label+'.jsonl')).read_bytes()
    rows = [json.loads(s) for s in raw.splitlines()]
    cfg = rows[0]
    require(len(rows)==67 and cfg['phase']=='setup' and rows[-1]['phase']=='complete', 'partial run')
    instance = cfg['instance']
    app = root/label
    require(raw==(app/'work'/'phase6'/instance/'raw.jsonl').read_bytes(), 'different evidence')
    require(cfg['benchmark']==hashlib.sha256((app/'qa'/'benchmark6.py').read_bytes()).hexdigest(), 'script mismatch')
    identity = [cfg[k] for k in ('port','pg','os','logical','benchmark','python')]
    group = {}
    for row in rows[1:-1]:
        group.setdefault(row['phase'],[]).append(row)
    for phase, values in group.items():
        if phase!='probe':
            require([r['round'] for r in values]==[1,2,3,4,5],phase)
    require(len({r['batch'] for r in group['import']})==5, 'distinct imports')
    for i,source in enumerate(group['input'],1):
        require(source['seed']==61227+i and len(source['files'])==6, 'seed')
        identity.append(source['files'])
    require(not reference or reference==identity, 'inputs or environment differ')
    for row in group['replay']:
        require([row[k] for k in ('raw','due','excess','short','jobs','pub')]==[5200000,5200000,80,80,160,1], 'replay')
    for row in group['check']:
        require(row['claimed']==row['events']==11, 'unpaired audit')
    unexpected = {}
    for action in ('detail','distinct','compete'):
        errors = 0
        for row in group[action]:
            req = row['requests']
            require(sorted(r['index'] for r in req)==list(range(10)), 'duplicate request')
            accepted = sum(r['code']==200 and r['ok'] is True for r in req)
            conflict = sum(r['code']==409 and r['ok'] is False for r in req)
            if action=='compete':
                errors += 10-min(1,accepted)-min(9,conflict)
            else:
                errors += 10-accepted
        unexpected[action] = errors
    details = [r for trial in group['detail'] for r in trial['requests']]
    times = sorted(r['ms'] for r in details)
    under = sum(r['code']==200 and r['ok'] and r['ms']<1000 for r in details)
    duration = [r['total_ms'] for r in group['import']]
    medians = {p:statistics.median(r['ms'] for r in group[p]) for p in ('replay','desk','assist','start')}
    report = dict(instance=instance,sha256=hashlib.sha256(raw).hexdigest(),start=cfg['utc'],end=rows[-1]['utc'],
                  imports_ms=duration,details=len(details),under_1s=under,p50=times[24],p95=times[47],max_ms=times[-1],
                  median_ms=medians,cpu_pct=[r['host_cpu_pct'] for r in group['import']],unexpected=unexpected,
                  threshold_met=under>=48 and max(duration)<=60000 and not any(unexpected.values()))
    check = root/('perf-'+label)/'check.json'
    if check.is_file():
        audit = json.loads(check.read_bytes())
        require(audit['instance']==instance and len(audit['results'])==5,'wrong database')
        for i,r in enumerate(audit['results']):
            require(r['round']==i+1 and r['batch']==group['import'][i]['batch'], 'batch')
            require(r['counts']=={'OK':9840,'SHORT':80,'EXCESS':80} and r['tickets']==r['required']==160
                    and r['documents']==6 and r['checked']==10000 and r['ok'] and not r['missed_cents']
                    and not (r['missing'] or r['unneeded'] or r['finding_mismatch']), 'reconcile')
        report.update(invoice_rows=50000,tickets=800,missed_cents=0)
    return identity,report

if __name__=='__main__':
    root = Path(sys.argv[1])
    identity = None
    for label in sys.argv[2:]:
        identity, summary = inspect_run(root,label,identity)
        print(json.dumps(dict(label=label,**summary)))
