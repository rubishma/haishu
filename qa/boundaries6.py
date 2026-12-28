"""Probe only the inbound gates, with a synthetic CSV header and repeated row."""
import sys,json
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from haishu.web.staging import _check_upload,FILE_LIMIT,ROW_LIMIT,TOTAL_LIMIT

def probe():
    header=(Path(__file__).resolve().parents[1]/'outputs/第一阶段_v1.0_20261226/复现/单据/invoice.csv').read_bytes().splitlines()[0]+b'\n'
    line=b'AC1,LOAD01,L00001,P100001,T100001,BASE,6.00,USD,2026-11-26\n'
    for n,newline,expected in [(20000,True,[]),(20001,True,['FILE_FORMAT']),
                                (100000,True,['FILE_SIZE']),(1000000,True,['FILE_SIZE'])]:
        data=header+line*n
        issues=[]
        _check_upload({'invoice.csv':data},issues)
        actual=[r['code'] for r in issues]
        yield dict(rows=n,bytes=len(data),final_lf=newline,expected=expected,actual=actual,ok=actual==expected)

if __name__=='__main__':
    cases=list(probe())
    with Path(sys.argv[1]).open('x',encoding='utf8') as f:
        json.dump(dict(file_limit=FILE_LIMIT,row_limit=ROW_LIMIT,batch_limit=TOTAL_LIMIT,cases=cases),f,indent=2)
        f.write('\n')
    print(cases)
    sys.exit(0 if all(r['ok'] for r in cases) else 1)
