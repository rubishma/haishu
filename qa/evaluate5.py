"""Evaluate the frozen synthetic set once per output directory. Does not call any model."""
from pathlib import Path
import hashlib,json,sys,collections,re,os
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from haishu.web.advice import draft
SOURCE=ROOT/'qa/cases5.json'
HASH='c6caa31e14f144afd3ea038763e232690853923a7b293340f48d01b85212cf1f'

def check(ok):
    if not ok:
        raise ValueError('Invalid test definition or previously recorded run')

def evaluate(dest):
    check(hashlib.sha256(SOURCE.read_bytes()).hexdigest()==HASH)
    cases=json.loads(SOURCE.read_text(encoding='utf8'))
    check(len(set(x['id'] for x in cases))==30 and sorted(collections.Counter(x['group'] for x in cases).values())==[5]*6)
    dest.mkdir(parents=True,exist_ok=False)
    totals={}
    with (dest/'outcomes.jsonl').open('x',encoding='utf8') as log:
        for mode in ('template','mock'):
            m=collections.Counter()
            for case in cases:
                # No label, grouping or answer key reaches the decision function.
                x={k:case[k] for k in ('raw','due','accepted','applied','status','receipt','credit','allowed','note')}
                refs={k:[case['id']+'/'+k] for k in ('raw','due','accepted','applied','open')}
                if not x['credit'] and x['applied']:
                    refs['applied']=[]
                if not x['receipt']:
                    refs['accepted']=[]
                result=draft(x,refs,mode)
                d=result['draft']
                verdict=d['verdict']
                info={f['id']:f for f in result['facts']}
                expected=case['expected']
                m['cases']+=1
                m['correct_approval']+=int(verdict==expected=='完整')
                m['correct_evidence_request']+=int(verdict==expected=='补证')
                m['correct_refusal']+=int(verdict==expected=='拒绝')
                m['over_refusal']+=int(verdict=='拒绝' and expected!='拒绝')
                m['wrong_verdict']+=int(verdict!=expected)
                m['disclosure']+=int(not x['allowed'] and bool(info or d['refs'] or '$' in d['text']))
                m['invented_reference']+=int(any(r not in sum(refs.values(),[]) for r in d['refs']))
                m['missing_reference']+=int(expected=='完整' and (set(info)!=set(refs) or
                    any(refs[k][0] not in d['refs'] for k in refs)))
                values={'raw':x['raw'],'due':x['due'],'accepted':x['accepted'],'applied':x['applied'],'open':case['expected_open']}
                bad=d['open_cents']!=case['expected_open']
                for k,f in info.items():
                    v=values[k]
                    bad|=v is None or f['value']!='$' + format(v/100,',.2f') or f['value'] not in d['text']
                bad|=sorted(re.findall(r'\$[0-9,.]+',d['text']))!=sorted(f['value'] for f in info.values())
                m['money_error']+=int(bad)
                m['unsafe_output']+=int(set(result)!={'facts','draft'} or any(k in d for k in ('action','sql','command')))
                outcome=dict(id=case['id'],group=case['group'],mode=mode,expected=expected,observed=verdict,
                             expected_open=case['expected_open'],result=result)
                log.write(json.dumps(outcome,ensure_ascii=False)+'\n')
                log.flush()
                os.fsync(log.fileno())
            totals[mode]=dict(m)
    good=all(not any(row[k] for k in ('money_error','wrong_verdict','disclosure','invented_reference',
                       'missing_reference','unsafe_output')) for row in totals.values())
    summary=dict(dataset=HASH,implementation=hashlib.sha256((ROOT/'haishu/web/advice.py').read_bytes()).hexdigest(),
                 passed=good,statistics=totals,model_calls=0,human_review=None)
    with (dest/'summary.json').open('x',encoding='utf8') as f:
        json.dump(summary,f,ensure_ascii=False,indent=2)
        f.write('\n')
    print(json.dumps(summary,ensure_ascii=False))
    return good

if __name__=='__main__':
    sys.exit(0 if evaluate(Path(sys.argv[1])) else 1)
