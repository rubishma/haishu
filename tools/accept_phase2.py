"""Fresh-process proof of replay, file-level provenance and error handling."""
from pathlib import Path
import csv
import hashlib
import json
import shutil
import tempfile
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from demo import SOURCE,run,showcase


def check(value, text):
    if not value:
        raise ValueError(text)


def signature(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def rows(path):
    with path.open(encoding='utf-8-sig',newline='') as f:
        return list(csv.DictReader(f))


def verify():
    with tempfile.TemporaryDirectory() as temp:
        home=Path(temp)
        src=home/'input'
        shutil.copytree(SOURCE,src)
        before={p.name:signature(p) for p in src.iterdir()}
        logs=[]
        for folder in ('one','two'):
            for round_no in range(2):
                directory,meta=run(src,home/folder,'2026-12-07')
                check(meta['replay']==bool(round_no),'replay')
                check(meta['new_charge_count']==(0 if round_no else 4),'new charges')
                keys=('findings','charges','balances','fulfillment','rejected')
                sums={key:signature(directory/(key+'.csv')) for key in keys}
                logs.append((sums,meta['normalized_inputs'],meta['summary']))
        check(all(log==logs[0] for log in logs),'non-deterministic CSV')
        check(before=={p.name:signature(p) for p in src.iterdir()},'modified inputs')
        print('PASS two empty histories, two runs each, original inputs unchanged')
        print('PASS same summaries, normalized sources, 5 identical CSV files')
        print(json.dumps(logs[0][0],sort_keys=True))
        cases=showcase(home/'preview')
        check(len(cases)==9,'case count')
        for idx,(title,folder,meta) in enumerate(cases):
            s=meta['summary']
            expected=[('待核实',1400,None),('待核实',1400,None),('待抵扣',1400,600),
                      ('待抵扣',1400,600),('部分抵扣',1400,200),('结清',1400,0),
                      ('重开',1400,200),('排除',2000,None),('待补证',None,None)][idx]
            check((s['status'],s['due_cents'],s['outstanding_cents'])==expected,folder)
            check(meta['replay']==bool(idx),folder+' replay')
            check(s['raw_cents']==2000 and s['net_cents']==2000-s['applied_cents'],folder+' money')
            detail=rows(home/'preview'/folder/'charges.csv')
            check(len(detail)==4 and sum(int(r['amount_cents']) for r in detail)==2000,folder+' charge total')
            inv=next(r for r in detail if r['line']=='NOV-04')
            check(inv['source_parcel']=='P02' and inv['parcel']==('P03' if idx==7 else 'P02'),folder+' evidence')
            check(inv['row']==('2' if idx==1 else '5'),folder+' original row')
            print('PASS',folder,s['status'],title)
        print('PASS demo')
if __name__=='__main__':
    verify()
