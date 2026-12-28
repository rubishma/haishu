"""python -m haishu reconcile --source DIR --as-of YYYY-MM-DD --out DIR"""
import argparse
import csv
import hashlib
import json
import os
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from . import CLI_RULE_VERSION
from .ingest import blocked, cents, day, issue, load, validate_scope
from .pricing import calculate
from .report import render

COLUMNS = {
    'charges':'account invoice line row source_parcel source_track parcel track fee amount amount_cents currency bill_date method proof revision allocations rate',
    'findings':'parcel fee ship_day actual_cents due_cents delta_cents code rate clause zone_proof lines source_rows',
    'balances':'account invoice line receipt confirmed_cents applied_cents outstanding_cents status credits as_of',
    'fulfillment':'shop order_id item required shipped remaining due_at status',
    'rejected':'file row severity code detail',
}


def dump(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, sort_keys=True, indent=2)+'\n',encoding='utf-8')


def digest(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,ensure_ascii=False).encode()).hexdigest()


def safe(value):
    # Preserve data in the JSON snapshot. Neutralize formula prefixes in spreadsheet exports.
    if isinstance(value,str) and value.lstrip().startswith(('=', '+', '-', '@')):
        return "'"+value
    return value


def write_reports(temp, meta, results):
    for name, fields in COLUMNS.items():
        with (temp/(name+'.csv')).open('w',newline='',encoding='utf-8-sig') as f:
            writer = csv.DictWriter(f,fieldnames=fields.split())
            writer.writeheader()
            for r in results.get(name,[]):
                writer.writerow({k:safe(v) for k,v in r.items()})
    (temp/'report.html').write_text(render(meta,results), encoding='utf-8')
    dump(temp/'batch.json',meta)


def compare(tables, root, ledger, errors):
    c = tables['controls'][0]
    scope = digest([c['account'],c['invoice']])
    current = {}
    for row in tables['invoice']:
        obj = {k:v for k,v in row.items() if k!='_row'}
        obj['amount'] = cents(obj['amount'])
        current[row['line']] = digest(obj)
    prior = ledger.get(scope)
    if not prior:
        return scope, current, False
    # Files are full statements. Same identity cannot acquire, lose or replace a line silently.
    previous = json.loads((root/prior['baseline']/'identities.json').read_text(encoding='utf-8'))
    if digest(previous)!=prior['signature']:
        raise RuntimeError('历史账单索引异常，请使用完整的原结果目录')
    if current!=previous:
        for r in tables['invoice']:
            if previous.get(r['line'])!=current[r['line']]:
                errors.append(issue('invoice',r['_row'],'REVISION_PENDING','账单行新增或变化，等待人工审核',True))
        if previous.keys()-current.keys():
            errors.append(issue('invoice',0,'REVISION_PENDING','旧账单行缺失，禁止覆盖',True))
    return scope, current, current==previous


def reconcile(args, out):
    pointer = out/'latest.json'
    if not pointer.exists() and any(out.glob('run-*/identities.json')):
        raise RuntimeError('历史索引缺失，停止发布。请先核对历史结果')
    ledger = json.loads(pointer.read_text(encoding='utf-8'))['ledger'] if pointer.exists() else {}
    t, files, errors = load(args.source,args.invoice,args.correction)
    if not blocked(errors):
        validate_scope(t,args.as_of,errors)
    controls_ok = not blocked(errors)
    summary,results,replay = {},{},False
    if not blocked(errors):
        scope, signature, replay = compare(t,out,ledger,errors)
    if not blocked(errors):
        summary,results = calculate(t,args.as_of,errors)
    failed = blocked(errors)
    run_id = 'run-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')+'-'+uuid4().hex[:8]
    dest = out/run_id
    temp = out/('.preparing-'+run_id)
    temp.mkdir()
    if failed:
        summary, results = {}, {}
    for i in errors:
        i.setdefault('severity','REVIEW')
        role = i['file'].removesuffix('.csv')
        if role in files:
            i['file'] = files[role]['name']
    results['rejected'] = errors
    meta = dict(run_id=run_id,as_of=args.as_of,rule_version=CLI_RULE_VERSION,currency='USD',
                outcome='BLOCKED' if failed else ('REVIEW' if errors else 'COMPLETE'),
                replay=replay,inputs=files,summary=summary,issue_count=len(errors),
                rows={k:len(v) for k,v in results.items()},controls=t['controls'],
                actual_rows=len(t['invoice']),control_passed=controls_ok,
                normalized_inputs=digest({k:sorted(digest({f:v for f,v in r.items() if f!='_row'})
                                                   for r in rows) for k,rows in t.items()}))
    if not failed:
        dump(temp/'identities.json',signature)
        entry = ledger.setdefault(scope,dict(baseline=run_id,signature=digest(signature)))
        entry['last_run'] = run_id
        entry['highest_as_of'] = max(entry.get('highest_as_of',''),args.as_of)
        meta.update(baseline=entry['baseline'],historical=args.as_of<entry['highest_as_of'],
                    charge_action='REPLAY' if replay else 'NEW',
                    new_charge_count=0 if replay else len(signature))
        dump(temp/'inputs.json',t)
    write_reports(temp,meta,results)
    temp.rename(dest)
    if not failed:
        new_pointer = out/('.latest-'+run_id+'.tmp')
        dump(new_pointer,dict(run_id=run_id,ledger=ledger))
        os.replace(new_pointer,pointer)
    print(json.dumps(dict(run_dir=str(dest),outcome=meta['outcome'],replay=replay,
                          summary=summary,issue_count=len(errors)),ensure_ascii=False))
    return 2 if failed else 0


def main():
    parser = argparse.ArgumentParser(description='海枢 单账单运费核算')
    sub = parser.add_subparsers(dest='action',required=True)
    cmd = sub.add_parser('reconcile')
    cmd.add_argument('--source',required=True,type=Path,help='模板 CSV 目录')
    cmd.add_argument('--out',required=True,type=Path,help='输出及历史目录')
    cmd.add_argument('--as-of',required=True,type=lambda x:day(x).isoformat(),help='截至本地日 YYYY-MM-DD')
    cmd.add_argument('--invoice',type=Path,help='替代 invoice.csv 的账单路径')
    cmd.add_argument('--correction',type=Path,help='显式启用补发更正文件')
    args = parser.parse_args()
    out = args.out.resolve()
    if out==args.source.resolve() or args.source.resolve() in out.parents:
        parser.error('请将结果目录设在原始单据目录之外')
    try:
        out.mkdir(parents=True,exist_ok=True)
        # Only a local writer lock. Batch snapshots, not this file, hold the business data.
        lock = sqlite3.connect(str(out/'.writer.sqlite'),timeout=3)
        try:
            lock.execute('BEGIN IMMEDIATE')
            return reconcile(args,out)
        finally:
            lock.close()
    except (OSError,ValueError,RuntimeError,KeyError,sqlite3.Error,csv.Error) as exc:
        print(json.dumps(dict(outcome='ERROR',error=str(exc)),ensure_ascii=False),file=sys.stderr)
        return 3


if __name__=='__main__':
    sys.exit(main())
