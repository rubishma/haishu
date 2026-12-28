"""Offline round-three evidence audit. Uses only the standard library."""
from pathlib import Path
import hashlib
import json
from statistics import median
from quality_recheck import check_dense, require, load

OUT = Path(__file__).resolve().parents[1]/'outputs'
E = OUT/'专项质量_第三轮/evidence'


def rows(path):
    return load(E/path)


def content(path):
    return (E/path).read_text('utf-8-sig')


def single(path, event):
    row, = [r for r in rows(path) if r['event']==event]
    return row


def run():
    manifest = json.loads(content('sha256.json'))
    require(manifest == {p.relative_to(E).as_posix():hashlib.sha256(p.read_bytes()).hexdigest()
            for p in E.rglob('*') if p.is_file() and p.name!='sha256.json'}, 'evidence change')
    for label in ('base','fixed','release','legacy','final'):
        require('PASS same-machine' in content(label+'-install.txt'), label)
    for label in ('release','final','final-reg'):
        steps=[s.split() for s in content(label+'/index.txt').splitlines()]
        require([s[3] for s in steps if s[2]!='0']==(['restoreUp'] if label=='release' else []),label)
    require('FAILED (failures=10)' in content('base/ops-boot.txt') and
            'guide login 401' in content('base/mismatched.txt') and
            'preserved True blocked True' in content('final/mismatched.txt') and
            'original login OK' in content('final/mismatched.txt'), 'accounts')
    for label in ('release','final'):
        checks = single(label+'/lifecycle.txt','checks')
        require(len(checks)==7 and all(checks.values()), 'lifecycle')
        require(single(label+'/lifecycle.txt','outage')['ready']==503, 'ready')
    for label in ('base','release'):
        route=label+'/operator.jsonl'
        retry=single(route,'recovered')
        require(retry['status']==200 and retry['filterRetained'] and
                retry['staleError']==(label=='base') and single(route,'source')['bytes']==274,'read recovery')
    old = json.loads(content('legacy/compareOld.txt'))
    after = json.loads(content('final/compare.txt'))
    restored = json.loads(content('final/restore.txt'))
    require(restored.pop('elapsed_ms')>=0 and restored==after,'cli restore')
    for step,reference in [('restoreUp2',old),('restoreBack',after)]:
        bad,ok,overwrite,verified = rows('release/'+step+'.txt')
        require((bad['cause'],bad['imports'],overwrite['cause'],overwrite['imports'])==
                ('checksum',0,'not empty',9),'restore rejected')
        require(verified['all_tables'] and verified['no_sessions'] and reference['ok'] and
                len(reference['hashes'])==13 and ok['counts']==reference['counts'] and
                ok['balances']==reference['balances'] and ok['schema']==6,'restore')
    require({k for k in old['hashes'] if old['hashes'][k]!=after['hashes'][k]}==
            {'jobs','requests','audit'}, 'only claim changes')
    require(old['attachments']==after['attachments'] and len(after['attachments'])==64,'attachments')
    for counts in rows('task_counts.jsonl'):
        require(counts['sha256']==old['hashes']['tasks'] and
                counts['counts']=={'preview done 200':11,'publish done 200':5,'publish failed 409':5}, 'history')
    digest = rows('legacy/raw.jsonl')[0]['meta']['files']['invoice.csv']
    for step in ('original','upgrade','back'):
        r = single('release/'+step+'.txt','live')
        require((r['status_at_login'],r['version'])==(('claimed',2) if step=='back' else ('open',1))
                and r['source_sha256']==digest and r['isolation_404']==6 and
                (r['confirmed'],r['applied'],r['outstanding'])==(600,201,399),'live '+step)
    faults=[json.loads(s) for s in content('release/faults.txt').splitlines() if s.startswith('{')]
    require(sum(r.get('exit')==71 for r in faults)==6 and
            [r['status'] for r in faults if r['point']=='timeout']==['retry','retry','failed'] and
            faults[-1]['point']=='manual-retry' and faults[-1]['status']=='done','worker')
    recovered=[r for r in faults if r['point']=='recovered']
    require(len(recovered)==6 and all(r['jobs']==r['publishes']==r['active']==1 and
            r['raw']-r['due']==r['cap']==600 for r in recovered),'crash replay')
    scope='release/scope.jsonl'
    req=[r for r in rows(scope) if r['event']=='request']
    require(len(req)==94 and all(r['code'] in (r['expected'] if isinstance(r['expected'],list)
            else [r['expected']]) for r in req) and sorted(single(scope,'race')['codes'])==[200,409]
            and single(scope,'verified')['revoked']==3,'isolation')
    first,second,third=rows('release/http.txt')
    require(first['missing_http']==[409,409] and first['restored'] and
            int(second['js'])==second['expected'] and third['issues']==['CENT_RANGE'],'amount/evidence')
    for name,n in [('tests',46),('extra',39)]:
        report=content('final-reg/'+name+'.txt')
        require('Ran '+str(n)+' tests' in report and report.strip().endswith('OK'),name)
    require('PASS Edge' in content('final-reg/edge.txt'),'Edge')
    hashes,metrics=check_dense(E/'release/dense.jsonl')
    prev,prior=check_dense(OUT/'专项质量_第二轮/evidence/dense.jsonl')
    require(hashes==prev,'input changed')
    path='release/pages.jsonl'
    walk=single(path,'traversal')
    require([walk[k] for k in ('pages','verified','duplicates','missing')]==[180,36000,0,0],'walk')
    prev_walk, = [r for r in load(OUT/'专项质量_第二轮/evidence/pages.jsonl') if r['event']=='traversal']
    require(prev_walk['ordered_id_sha256']==walk['ordered_id_sha256'],'ticket order changed')
    pages=[r for r in rows(path) if r['event']=='page']
    require(all(r['all_fields_equal'] and r['http']==200 for r in pages) and
            sum(r['group']=='all' for r in pages)==180 and single(path,'complete')['filters']==15 and
            sum(r['event']=='invalid' and r['http'] in (400,422) for r in rows(path))==10,'pages')
    first=[r for r in pages if r['group']=='first']
    require(len(first)==3 and all(r['returned']==50 for r in first),'first page')
    print('PASS',len(manifest),'files. R2 -> R3 preview ms',prior[-1]['preview_ms'],metrics[-1]['preview_ms'])
    print('first 50',median(r['ms'] for r in first),'ms',first[0]['bytes'],'bytes')
    for n in (20000,1):
        samples=[r for r in rows('release/batches.txt') if r['rows']==n]
        require(len(samples)==3 and all(r['http']==200 for r in samples),'samples')
        print(n,'rows',samples[0]['bytes'],'bytes',median(r['ms'] for r in samples),'ms')


if __name__=='__main__':
    run()
