"""Recompute round-one comparisons offline from JSONL, including every slow/error attempt."""
from pathlib import Path
from statistics import median
import json
import math
import sys


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def load(path):
    return [json.loads(line) for line in path.read_bytes().splitlines()]


def timings(rows):
    ms=sorted(r['ms'] for r in rows)
    n=len(ms)
    return dict(requests=n,errors=sum(not r['ok'] for r in rows),
                correct_under_1s=sum(r['ok'] and r['code']==200 and r['ms']<1000 for r in rows),
                p50_ms=ms[math.ceil(.5*n)-1],p95_ms=ms[math.ceil(.95*n)-1],max_ms=ms[-1])


def check_soak(path):
    rows=load(path)
    cfg=rows[0].copy()
    cfg.pop('utc')
    require([cfg[k] for k in ('sessions','accounts','target_s','rest_s')]==[20,1,90,1.5],'profile')
    result=rows[-1]
    require(result['phase']=='summary' and result['elapsed_s']>=90 and not result['logout_errors'],'duration')
    requests=[r for r in rows if r['phase']=='request']
    require([(r['wave'],r['index'],r['route']) for r in requests]==[
        (wave,i,'history' if wave%2 else 'detail') for wave in range(1,result['waves']+1)
        for i in range(20)],'missing attempt')
    summary={}
    for name in ('history','detail','all'):
        values=timings([r for r in requests if name=='all' or r['route']==name])
        logged=result if name=='all' else result['routes'][name]
        require(all(logged[k]==v for k,v in values.items()),'counts or nearest rank differ')
        summary[name]=dict(values,meets_95pct=values['correct_under_1s']*100>=95*values['requests'])
    return cfg,summary


def check_dense(path):
    rows=load(path)
    require(rows[0]['seed']==61228 and rows[-1]['event']=='complete','density run')
    cases=[(10000,1000),(10000,5000),(10000,10000),(20000,20000)]
    uploads=[r for r in rows if r['event']=='uploaded']
    require([(r['n'],r['bad']) for r in uploads]==cases+[(20001,20001)],'density steps')
    require([r['http'] for r in rows if r['event']=='refused' and r['n']==20001]==[422],'limit')
    summary=[]
    for n,bad in cases:
        group=[r for r in rows if (r.get('n'),r.get('bad'))==(n,bad)]
        published,=[r for r in group if r['event']=='published']
        totals=published['summary']
        require(published['verified']==bad and [totals[k] for k in (
            'raw_cents','due_cents','short_cents','excess_cents')]==[n*600,n*600,bad//2,bad//2],'amounts')
        data=dict(n=n,bad=bad,preview_ms=published['preview_ms'],publish_ms=published['publish_ms'])
        for name in ('desk','brief','detail','evidence','assist'):
            r,=[r for r in group if r['event']==name]
            samples=r['samples']
            require(len(samples)==3 and median(s['ms'] for s in samples)==r['ms'],'median')
            data[name]=dict(first_ms=samples[0]['ms'],median_ms=r['ms'],size=samples[0]['bytes'])
        summary.append(data)
    return [r['input_hash'] for r in uploads],summary


def check_recovery(log):
    recap={}
    for folder,n in [('faults',20001),('recovered',1000000)]:
        steps=load(log/folder/str(n)/'raw.jsonl')
        parts={r['event']:r for r in steps}
        require(steps[-1]['event']=='complete' and len(parts)==len(steps),'incomplete or repeated run')
        manifest=parts['generate']['meta']
        ledger=parts['oracle']
        truth=ledger['truth']
        require(manifest['seed']==61227 and truth['files']==manifest['files'] and
                parts['originals']['checked']==6 and parts['export']['rows']==n and
                truth['checked']==n and truth['ok'] and not truth['missed_cents'] and
                ledger['jobs']==ledger['opened']==truth['required'] and ledger['releases']==1,'recovery')
        if n==20001:
            require(parts['restart']['received']['invoice.csv']==[1] and
                    parts['rollback']['external']==dict(status='preview',jobs=0,opened=0,releases=0)
                    and parts['rollback']['written']==ledger['jobs'],'restart or rollback')
        else:
            require(parts['upload']['sent']==0 and ledger['jobs']==16000,'restored upload replay')
        recap[folder]=dict(checked=n,jobs=ledger['jobs'],releases=ledger['releases'],
                           sent=parts['upload']['sent'],missed_cents=truth['missed_cents'])
    return recap


def check_burst(path):
    events=load(path)
    req=[r for r in events if r['phase']=='request']
    require([(r['wave'],r['index'],r['route']) for r in req]==[
        (wave,i,'evidence' if wave%2 else 'assist') for wave in range(1,11) for i in range(20)],
        'burst shape')
    require(len(set(r['ticket'] for r in req))==200,'distinct tickets')
    result=timings(req)
    require(events[-1]['phase']=='summary' and all(events[-1][k]==v for k,v in result.items()),'burst count')
    return dict(all=result,cold=timings(req[:20]),warm=timings(req[20:]),
                evidence=timings([r for r in req if r['route']=='evidence']),
                assist=timings([r for r in req if r['route']=='assist']))


def check_regression(root):
    from compare6 import audit
    old,previous=audit(root/'release.jsonl')
    new,current=audit(root/'fixed.jsonl')
    require(old==new and current['passed'],'different fixtures or regression')
    runs=json.loads((root/'perf-fixed'/'check.json').read_bytes())
    require(runs['instance']==current['instance'] and len(runs['results'])==5,'benchmark database')
    for row in runs['results']:
        require(row['ok'] and row['checked']==10000 and row['tickets']==row['required']==160 and
                row['documents']==6 and not row['missed_cents'] and not row['finding_mismatch'],'reconciliation')
    for label in ('fixed-log','perf-fixed','regress-log'):
        lines=(root/label/'index.txt').read_text(encoding='utf8').splitlines()
        require(all(row.split()[2]=='0' for row in lines),'nonzero exit in '+label)
    return dict(import_max=current['import']['total_ms']['maximum'],detail=current['detail'],
                replay=current['replay']['ms']['p50'],desk=current['desk']['ms']['p50'])


def verify_manifest(root):
    import hashlib
    expected=json.loads((root/'sha256.json').read_bytes())
    actual={p.relative_to(root).as_posix():hashlib.sha256(p.read_bytes()).hexdigest()
            for p in root.rglob('*') if p.is_file() and p!=root/'sha256.json'}
    require(expected==actual,'archived files changed')


def compare(root):
    verify_manifest(root)
    comparisons={}
    for label in ('baseline','fixed'):
        log=root/(label+'-log')
        cfg,soak=check_soak(log/'soak.jsonl')
        hashes,dense=check_dense(log/'dense.jsonl')
        if label=='baseline':
            reference=cfg,hashes
        else:
            require((cfg,hashes)==reference,'different workload')
            require(all(not r['errors'] and r['meets_95pct'] for r in soak.values()),'tail')
        scope=load(log/'scope.jsonl')
        require(scope[-1]['event']=='complete' and
                [sorted(r['codes']) for r in scope if r['event']=='race']==[[200,409]],'race')
        evidence,low,high=[json.loads(line) for line in (log/'http.txt').read_bytes().splitlines()[:3]]
        require(evidence['restored'] and low['js']==str(90*99999999999999),'control')
        if label=='baseline':
            require(evidence['missing_http']==[200,200] and int(high['js'])==high['expected']-1,'counterexample')
        else:
            require(evidence['missing_http']==[409,409] and high['status']=='blocked' and
                    not high['tickets'] and high['js']=='undefined' and 'CENT_RANGE' in high['issues'],'repair')
        comparisons[label]=dict(soak=soak,dense=dense)
    comparisons['recovery']=check_recovery(root/'fixed-log')
    comparisons['burst']=check_burst(root/'fixed-log'/'burst.jsonl')
    comparisons['regression']=check_regression(root)
    return comparisons


if __name__=='__main__':
    print(json.dumps(compare(Path(sys.argv[1])),indent=2))
