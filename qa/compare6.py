"""Check two unedited benchmark6 logs, including failures in the denominator."""
import json, math, statistics, sys
from pathlib import Path

def require(ok, label):
    if not ok:
        raise ValueError(label)

def stats(xs):
    xs=sorted(xs)
    return dict(n=len(xs),minimum=xs[0],mean=round(statistics.mean(xs),3),
                p50=xs[math.ceil(len(xs)*.5)-1],p95=xs[math.ceil(len(xs)*.95)-1],maximum=xs[-1])

def audit(path):
    rows=[json.loads(s) for s in Path(path).read_text(encoding='utf8').splitlines()]
    phases=['start','input','import','replay','desk','assist','detail','distinct','compete',
            'check','probe','probe','stop']
    require([r['phase'] for r in rows]==['setup']+phases*5+['complete'],'incomplete run')
    cfg=rows[0]
    key={k:cfg[k] for k in ('port','pg','python','os','logical','benchmark')}
    by={}
    for r in rows[1:-1]:
        phase=r.get('projection',r['phase'])
        by.setdefault(phase,[]).append(r)
        require(r['round']==len(by[phase]),'round order')
    require(len(by['slice'])==len(by['whole'])==5,'probes')
    key['inputs']=[(r['seed'],r['files'],r['bytes']) for r in by['input']]
    require([a[0] for a in key['inputs']]==list(range(61228,61233)),'seed')
    for r in by['replay']:
        require([r[k] for k in ['raw','due','excess','short','pub','jobs']]==[5200000,5200000,80,80,1,160],'ledger')
    require(all(r['claimed']==r['events']==11 for r in by['check']),'claim audit')
    result=dict(instance=cfg['instance'])
    for phase,fields in dict(start=['ms'],desk=['ms'],assist=['ms'],replay=['ms','db_growth'],
        whole=['fetch_ms','decode_ms','size'],slice=['fetch_ms','decode_ms','size'],
        **{'import':['total_ms','preview_ms','batch_ms','publish_ms','host_cpu_pct']}).items():
        result[phase]={k:stats([r[k] for r in by[phase]]) for k in fields}
    result['memory_free_mib']=stats([i for r in by['import'] for i in r['free_mib']])
    for phase in ('detail','distinct','compete'):
        all_requests=[]
        for row in by[phase]:
            rr=row['requests']
            require(sorted(x['index'] for x in rr)==list(range(10)),'users')
            if phase=='compete':
                require(sum(x['code']==409 for x in rr)==9 and sum(x['ok'] for x in rr)==1,'contention')
            all_requests+=rr
        ok=sum(x['ok'] for x in all_requests)
        conflicts=sum(x['code']==409 for x in all_requests)
        under=sum(x['ms']<1000 and x['ok'] for x in all_requests)
        result[phase]=dict(**stats([x['ms'] for x in all_requests]),ok=ok,conflicts=conflicts,
            unexpected=50-ok-(conflicts if phase=='compete' else 0),under_1s=under,percent=2*under)
    result['passed']=(result['import']['total_ms']['maximum']<=60000 and result['detail']['percent']>=95
        and result['distinct']['ok']==50 and result['compete']['ok']==5)
    return key,result

if __name__=='__main__':
    a,b,out=sys.argv[1:]
    inputs,before=audit(a)
    other,after=audit(b)
    require(inputs==other,'different inputs or test conditions')
    result=dict(inputs_equal=True,unit='ms except bytes, percentages and MiB',before=before,after=after)
    with Path(out).open('x',encoding='utf8') as f:
        json.dump(result,f,indent=2)
        f.write('\n')
    for item in (before,after):
        print(item['instance'],item['passed'],item['detail'],item['import']['total_ms'])
    sys.exit(0 if after['passed'] else 1)
