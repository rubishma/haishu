import sys,json
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from haishu.web import backup as b
from haishu.web.db import connect
from http_accept import check,passed

def run(source,target):
    check(source.startswith('qa') and target.startswith('qa'),'isolated QA only')
    p=b.create(source)
    meta=b.verify(p)
    print('snapshot',meta['cutoff'],p.name)
    corrupted=p.with_name('bad-'+p.name)
    with corrupted.open('xb') as f:
        f.write(p.read_bytes()[:-8])
    try:
        b.restore(corrupted,target)
    except ValueError:
        passed('truncated archive refused before write')
    else:
        raise AssertionError('corrupt backup accepted')
    a=b.restore(p,target)
    print(json.dumps(a,ensure_ascii=False))
    check(a['ok'] and b.compare(target,p)['ok'] and b.compare(source,p)['ok'],'mismatch')
    check(a['counts']['reversals']==1 and a['counts']['allocations']>=2,'incomplete finance test')
    totals=[sum(r[k] for r in a['balances']) for k in ('confirmed','applied','outstanding')]
    check(totals in ([600,400,200],[1200,1000,200]),'balance mismatch')
    try:
        b.restore(p,target)
    except ValueError:
        passed('overwrite refused')
    else:
        raise AssertionError('reused target')
    with connect(True,b.home(target)) as c:
        check(c.execute('SELECT count(*) n FROM sessions').fetchone()['n']==0,'active sessions copied')
    passed('A14 all tables, tickets, attachments, final event and USD cents '+str(totals))
    (b.home(target)/'restore-result.json').write_text(json.dumps(a,ensure_ascii=False),encoding='utf8')

if __name__=='__main__':
    run(*sys.argv[1:])
