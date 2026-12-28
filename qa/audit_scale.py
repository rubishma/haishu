"""Recompute the released scale evidence without a database, network or application."""
from collections import defaultdict
from pathlib import Path
import hashlib
import sys
import math
import statistics
import json

BASE=Path(__file__).resolve().parents[1]/'outputs'/'生产化强化_S0'/'evidence'


def require(value,message):
    if not value:
        raise ValueError(message)


def lines(path):
    return [json.loads(x) for x in path.read_bytes().splitlines()]


def check_size(root,n,restored=False):
    records=lines(root/('recovered.jsonl' if restored else f'{n}.jsonl'))
    events={r['event']:r for r in records}
    require(len(events)==len(records) and records[-1]['event']=='complete' and
            all(r['n']==n for r in records) and 'failure' not in events,'incomplete run')
    m=events['generate']['meta']
    r=events['oracle']
    t=r['truth']
    groups=(n-n//5)//100
    cents=600*(n-n//5)+200*(n//5)
    require(m['seed']==61227 and t['files']==m['files'] and len(t['files'])==6 and
            t['counts']==m['counts'] and t['invoice']==m['invoice']==f'SC{n}-61227','source identity')
    require(events['originals']['checked']==6 and events['export']['rows']==t['checked']==n and
            t['raw_cents']==t['due_cents']==m['raw_cents']==m['due_cents']==cents and
            t['excess']==t['short']==groups and t['short_cents']==t['excess_cents']==100*groups and
            t['normal']==n-2*groups and t['ok'] and not any(t[k] for k in ('missed_cents','missing','extra')),
            'amount or anomaly mismatch')
    require(r['releases']==1 and r['status']=='active' and
            r['jobs']==r['opened']==t['tickets']==t['required']==2*groups and
            events['finish']['bid']==events['replay']['bid'],'publish mismatch')
    if restored:
        require('publish' not in events and events['upload']['sent']==0,'unexpected write')
        return m
    require(events['publish']['bid']==events['finish']['bid'] and
            events['upload']['sent']==events['manifest']['parts']-int(n==20001),'part count')
    if n==20001:
        require(events['restart']['received']['invoice.csv']==[1] and events['duplicate_line']['http']==422
                and events['rollback']['external']==dict(status='preview',jobs=0,opened=0,releases=0)
                and events['rollback']['written']==320,'fault evidence')
    phases=['manifest','upload','finish','publish','replay','originals','export','oracle']
    return dict(rows=n,bytes=m['bytes'],parts=events['manifest']['parts'],jobs=r['jobs'],
                low_mib=events['complete']['low_mib'],ms={k:events[k]['ms'] for k in phases})


def audit(root):
    sizes=[check_size(root,n) for n in [10000,20001,100000,1000000]]
    confirmed=[check_size(root/'repeat',n) for n in [10000,20001,100000,1000000]]
    for item in sizes:
        f=str(item['rows'])+'.jsonl'
        require(lines(root/f)[0]['meta']==lines(root/'repeat'/f)[0]['meta'],'confirmation identity')
    m=check_size(root,1000000,True)
    require(m==lines(root/'1000000.jsonl')[0]['meta'],'restored source')
    restore=json.loads((root/'restore.json').read_bytes())
    require(restore['ok'] and not restore['differences'] and restore['jobs']==sum(r['jobs'] for r in sizes)
            and restore['counts']['imports']==4 and len(restore['hashes'])==13,'restore')
    events=lines(root/'soak.jsonl')
    waves=defaultdict(list)
    for row in events:
        if row['phase']=='request':
            waves[row['wave']].append(row)
    end=events[-1]
    require(end['phase']=='summary' and end['elapsed_s']>=90 and end['waves']==len(waves)
            and all(sorted(r['index'] for r in rows)==list(range(20)) for rows in waves.values()),'load shape')
    req=[r for rows in waves.values() for r in rows]
    p95=sorted(r['ms'] for r in req)[math.ceil(len(req)*.95)-1]
    require(len(req)==end['requests'] and p95==end['p95_ms'] and
            sum(r['ok'] and r['ms']<1000 for r in req)==end['correct_under_1s'] and
            sum(not r['ok'] for r in req)==end['errors'],'load summary')
    speed={}
    for label in ('before','after','final'):
        path=root/(label+'.jsonl')
        rows=lines(path)
        require(rows[-1]['phase']=='complete' and
                rows[0]['benchmark']==hashlib.sha256((Path(__file__).parent/'benchmark6.py').read_bytes()).hexdigest(),
                'benchmark')
        inputs=[r['files'] for r in rows if r['phase']=='input']
        if label=='before':
            reference=inputs
        require(len(inputs)==5 and inputs==reference,'unmatched fixtures')
        speed[label]={name:statistics.median(r[k] for r in rows if r['phase']==phase)
            for name,phase,k in [('desk_ms','desk','ms'),('replay_ms','replay','ms'),
                                 ('replay_growth','replay','db_growth'),('import_ms','import','total_ms')]}
    return dict(sizes=sizes,confirmed=confirmed,soak=end,speed=speed)


if __name__=='__main__':
    print(json.dumps(audit(Path(sys.argv[1]) if len(sys.argv)>1 else BASE),indent=2))
