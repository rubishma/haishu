"""Standard-library audit for round 2. Keep the previous round beside this one."""
from pathlib import Path
import hashlib
import json
from statistics import median
from quality_recheck import check_soak, check_dense, check_burst, load, require


def audit():
    outputs=Path(__file__).resolve().parents[1]/'outputs'
    orig=outputs/'专项质量_第一轮'/'evidence'/'fixed-log'
    now=outputs/'专项质量_第二轮'/'evidence'
    manifest=json.loads((now/'sha256.json').read_bytes())
    require(manifest=={p.relative_to(now).as_posix():hashlib.sha256(p.read_bytes()).hexdigest()
                       for p in now.rglob('*') if p.is_file() and p.name!='sha256.json'},'manifest')
    require(all(line.split()[2]=='0' for line in (now/'index.txt').read_text('utf8').splitlines()),'exit codes')
    pages=load(now/'pages.jsonl')
    require(pages[1]['http']==401 and pages[-1]['event']=='complete','incomplete')
    samples=[r for r in pages if r['event']=='page']
    require(all(r['all_fields_equal'] and r['http']==200 and r['total']==r['expected_total']
                and r['next_before']==r['expected_next'] and r['returned']==r['expected'] for r in samples),'page')
    walk=[r for r in samples if r['group']=='all']
    require(len(walk)==180 and sum(r['returned'] for r in walk)==36000,'coverage')
    require(all(a['last_id']==a['next_before']==b['params']['before'] and b['first_id']<a['last_id']
                for a,b in zip(walk,walk[1:])) and walk[-1]['next_before'] is None,'cursor')
    coverage,=[r for r in pages if r['event']=='traversal']
    require(coverage['verified']==36000 and not coverage['duplicates'] and not coverage['missing'],'traversal')
    bad=[r for r in pages if r['event']=='invalid']
    require(len(bad)==10 and all(r['http'] in (400,422) for r in bad),'validation')
    require(len([r for r in samples if r['group'] in ('other','clerk2') and r['total']==0])==4,'scope')
    require(len([r for r in samples if r['group']=='filtered'])==15,'filters')
    initial=[r for r in samples if r['group']=='first']
    require(len(initial)==3 and all(r['returned']==50 for r in initial),'screen')
    old,prior=check_dense(orig/'dense.jsonl')
    new,current=check_dense(now/'dense.jsonl')
    require(old==new,'fixture')
    size=prior[-1]['desk']['size']
    material=load(now/'material.txt')
    require(sum(r['parcels'] for r in material[:-1])==36000,'parcel coverage')
    ui=load(now/'pagesEdge.txt')
    require(ui[-1]['step']=='complete' and ui[-1]['publishRequests']==1 and
            any(r.get('sizes')==[50,50,50,10] for r in ui) and any(r.get('rows')==10000 for r in ui),'edge')
    state=load(now/'scope.jsonl')
    require(state[-1]['event']=='complete' and any(sorted(r.get('codes',[]))==[200,409] for r in state),'race')
    old_cfg,old_stats=check_soak(orig/'soak.jsonl')
    new_cfg,new_stats=check_soak(now/'soak.jsonl')
    require(old_cfg==new_cfg,'soak profile')
    previous=check_burst(orig/'burst.jsonl')
    burst=check_burst(now/'burst.jsonl')
    for row in [*burst.values(),*new_stats.values()]:
        require(not row['errors'] and row['correct_under_1s']*100>=95*row['requests'],'tail')
    return dict(prior_bytes=size,page_bytes=initial[0]['bytes'],page_median_ms=median(r['ms'] for r in initial),
                traversal=coverage,evidence=material[-1],prior_burst=previous,burst=burst,
                prior_soak=old_stats,soak=new_stats)


if __name__=='__main__':
    print(json.dumps(audit(),indent=2))
