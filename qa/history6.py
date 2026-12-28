"""Frozen synthetic history and counterexamples. No live service or persistent ledger."""
import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from haishu.web.staging import stage

SOURCE = ROOT/'outputs'/'第一阶段_v1.0_20261226'/'复现'/'单据'
# Independent oracle in USD cents. P01/P02 cost 600 each plus one 200 remote fee.
# Four charges sum to 2000. 600 is accepted Nov 29. The two offsets only
# count once *recorded*. Reversing the second offset restores 200 outstanding.
# Columns: branch, date, status, raw, due, delta, confirmed, applied, open,
# net charge, eligible credit IDs, distinct issue codes.
CASES = (
    ('normal', '11-25', '正常', 1400, 1400, 0, None, 0, None, 1400, '', ''),
    ('main', '11-25', '待核实', 2000, 1400, 600, None, 0, None, 2000, '', ''),
    ('main', '11-29', '待抵扣', 2000, 1400, 600, 600, 0, 600, 2000, '', ''),
    ('main', '11-30', '待抵扣', 2000, 1400, 600, 600, 0, 600, 2000, '', ''),
    ('main', '12-06', '待抵扣', 2000, 1400, 600, 600, 0, 600, 2000, '', ''),
    ('main', '12-07', '部分抵扣', 2000, 1400, 600, 600, 400, 200, 1600, 'DEC-07', ''),
    ('main', '12-17', '部分抵扣', 2000, 1400, 600, 600, 400, 200, 1600, 'DEC-07', ''),
    ('main', '12-18', '结清', 2000, 1400, 600, 600, 600, 0, 1400, 'DEC-07 DEC-08', ''),
    ('undo', '12-18', '结清', 2000, 1400, 600, 600, 600, 0, 1400, 'DEC-07 DEC-08', ''),
    ('undo', '12-19', '重开', 2000, 1400, 600, 600, 400, 200, 1600, 'DEC-07', ''),
    ('correction', '11-26', '排除', 2000, 2000, 0, None, 0, None, 2000, '', ''),
    ('missing_map', '11-26', '待复核', 2000, 1400, 600, None, 0, None, 2000, '', 'CORRECTION_PENDING'),
    ('correction', '12-18', '待复核', 2000, 2000, 0, None, 0, None, 2000, '', 'UNASSIGNED_CREDIT UNMATCHED_RECEIPT'),
    ('no_rate', '11-25', '待补证', 2000, None, None, None, 0, None, 2000, '', 'RATE_MISSING'),
    ('mixed', '11-25', '阻断', None, None, None, None, None, None, None, '', 'CURRENCY'),
    ('shared_proof', '12-18', '待复核', 2000, 1400, 600, 600, 0, 600, 2000, '', 'SHARED_PROOF'),
    ('over', '12-18', '待复核', 2000, 1400, 600, 600, 400, 200, 1600, 'DEC-07', 'OVER_CREDIT'),
)
FIELDS = ('raw_cents', 'due_cents', 'delta_cents', 'confirmed_cents', 'applied_cents',
          'outstanding_cents', 'net_cents')


def sources():
    files = {f.name: f.read_bytes() for f in SOURCE.glob('*.csv')}
    mapping = files.pop('alternative.csv')
    invoice = files['invoice.csv']
    credit = files['credits.csv']
    return {
        'main': files,
        'normal': {**files, 'invoice.csv': b'\n'.join(invoice.splitlines()[:-1])+b'\n',
                   'controls.csv': files['controls.csv'].replace(b'4,20.00', b'3,14.00')},
        'undo': {**files, 'reversals.csv': b'reversal,credit,effective,recorded,proof\n'
                                          b'U2,DEC-08,2026-12-19,2026-12-19,CANCEL2\n'},
        'correction': {**files, 'alternative.csv': mapping},
        'missing_map': {**files, 'alternative.csv': mapping.replace(b'W3+MAP3', b'W3')},
        'no_rate': {k: v for k, v in files.items() if k != 'rates.csv'},
        'mixed': {**files, 'invoice.csv': invoice.replace(b'USD', b'EUR', 1)},
        'shared_proof': {**files, 'credits.csv': credit.replace(b'SET2', b'SET4')},
        'over': {**files, 'credits.csv': credit.replace(b'-2.00', b'-2.01')},
    }


def manifest(branches):
    return {k: {n: hashlib.sha256(v).hexdigest() for n, v in sorted(files.items())}
            for k, files in branches.items()}


def observed(files, day):
    r = stage(files, day)
    summary = r['summary']
    got = {k: summary.get(k) for k in FIELDS}
    got.update(status='阻断' if r['blocked'] else summary['status'],
               eligible=sorted(c['credit'] for c in r['candidates']['credits']),
               issues=sorted({e['code'] for e in r['issues']}),
               blocked=r['blocked'])
    return got


def run():
    branches = sources()
    before = manifest(branches)
    results = []
    for name, date, status, *values, ids, issues in CASES:
        day = '2026-'+date
        expected = dict(zip(FIELDS, values))
        expected.update(status=status, eligible=ids.split(), issues=issues.split(), blocked=status=='阻断')
        actual = observed(branches[name], day)
        diff = {k: {'expected': v, 'actual': actual[k]} for k, v in expected.items() if v != actual[k]}
        results.append(dict(branch=name, as_of=day, expected=expected, actual=actual, differences=diff))
    # Replay the closed and pre-settlement periods *after* later evidence was introduced.
    snapshots = [r for r in results if r['branch']=='main']
    replay = []
    for r in reversed(snapshots):
        with_undo = observed(branches['undo'], r['as_of'])
        original = observed(branches['main'], r['as_of'])
        replay.append(dict(as_of=r['as_of'], original_repeat=original, later_file=with_undo,
                           unchanged=original==with_undo==r['actual']))
    unchanged = before==manifest(branches)==manifest(sources())
    passed = sum(not r['differences'] for r in results)
    return dict(scope='合成单据时点投影，仅检查历史复算与输入不变，不验证数据库写权限',
                currency='USD', unit='cent', source_sha256=before, cases=results, reverse_replay=replay,
                inputs_unchanged=unchanged, passed=passed, total=len(results),
                ok=unchanged and passed==len(results) and all(r['unchanged'] for r in replay))


if __name__=='__main__':
    if len(sys.argv)!=2:
        sys.exit('Usage: python -B qa/history6.py output.json')
    with Path(sys.argv[1]).open('x', encoding='utf8') as stream:
        report = run()
        json.dump(report, stream, ensure_ascii=False, indent=2)
        stream.write('\n')
    print('history', report['passed'], '/', report['total'], 'replay',
          sum(r['unchanged'] for r in report['reverse_replay']), '/', len(report['reverse_replay']))
    sys.exit(0 if report['ok'] else 1)
