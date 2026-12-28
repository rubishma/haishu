"""Local synthetic wide CSV adapter only. Not a UPS format or connector.

Run python -m haishu.wide --layout H250 --source DIR --as-of YYYY-MM-DD --out DIR.
DIR contains wide.csv instead of invoice.csv, and the regular supporting CSVs.
Independent service acknowledgements and adjustments remain receipts.csv and
credits.csv. No inferred acknowledgements, credits, balances or tariff amounts.
"""
import argparse
import csv
import hashlib
import io
import json
import subprocess
import sys
from pathlib import Path
from uuid import uuid4

from .ingest import FIELDS, day, validate

# One-based positions in a deliberately invented local schema. No autodetection.
# The extension moves the charge and date columns, exercising layout drift.
LAYOUTS = {
    'H250': (250, True,  (2, 5, 17, 41, 79, 92, 205, 246, 250)),
    'H270': (270, True,  (2, 5, 17, 41, 79, 92, 225, 266, 270)),
    'N270': (270, False, (2, 5, 17, 41, 79, 92, 225, 266, 270)),
}
FIELDS_IN_ORDER = ('account','invoice','line','parcel','track','fee','amount','currency','bill_date')
SUPPORT = {'orders','items','parcels','rates','controls','receipts','credits','reversals','tracking'}
MAX_BYTES = 8 * 1024 * 1024


def normalize(raw: bytes, layout: str):
    """Reject omitted, shifted, surplus and unrecognized columns before accounting."""
    width, header, positions = LAYOUTS[layout]
    columns = dict(zip(FIELDS_IN_ORDER, positions))
    labels = [f'reserved_{i:03}' for i in range(1,width+1)]
    labels[0] = 'synthetic_layout'
    for name, col in columns.items():
        labels[col-1] = name
    reserved = [i for i in range(1,width) if i+1 not in positions]
    source = csv.reader(io.StringIO(raw.decode('utf-8-sig'), newline=''), strict=True)
    if header and next(source, None) != labels:
        raise ValueError('宽表表头或列位置不符合指定合成布局')
    normalized = io.StringIO(newline='')
    output = csv.DictWriter(normalized, fieldnames=FIELDS['invoice'].split(), lineterminator='\n')
    output.writeheader()
    count = 0
    for row in source:
        count += 1
        if (source.line_num != count+int(header) or len(row)!=width or row[0]!=f'SYNTH-{width}'
                or any(row[k] for k in reserved)):
            raise ValueError(f'宽表第 {source.line_num} 行存在列漂移、未知数据或错误布局')
        data = {name:row[col-1] for name,col in columns.items()}
        if (any(not v or v.strip()!=v or not v.isprintable() for v in data.values())
                or data['currency']!='USD' or data['fee'] not in ('BASE','REMOTE')):
            raise ValueError(f'宽表第 {source.line_num} 行缺字段、币种或费项异常')
        validate('invoice', data)
        output.writerow(data)
    if not count:
        raise ValueError('宽表无收费行')
    return normalized.getvalue().encode('utf8'), dict(
        synthetic=True, layout=layout, width=width, header=header, columns_one_based=columns,
        rows=count, input_first_data_row=2 if header else 1, output_first_data_row=2)


def convert(folder: Path, out: Path, layout: str):
    if out == folder or folder in out.parents:
        raise ValueError('输出目录不能位于输入目录内')
    allowed = {k+'.csv' for k in SUPPORT} | {'wide.csv'}
    if any(p.name not in allowed for p in folder.glob('*.csv')):
        raise ValueError('存在其他 CSV，不能静默跳过或合并账单')
    with (folder / 'wide.csv').open('rb') as stream:
        raw = stream.read(MAX_BYTES+1)
    if len(raw) > MAX_BYTES:
        raise ValueError('本合成转换入口单份宽表限 8 MiB')
    mapped, manifest = normalize(raw, layout)
    manifest.update(source='wide.csv', source_sha256=hashlib.sha256(raw).hexdigest(),
                    mapped_sha256=hashlib.sha256(mapped).hexdigest())
    # A new directory for each conversion preserves previous source row mappings.
    dest = out / 'wide' / uuid4().hex
    dest.mkdir(parents=True,exist_ok=False)
    (dest / 'invoice.csv').write_bytes(mapped)
    (dest / 'mapping.json').write_text(json.dumps(manifest,indent=2)+'\n',encoding='utf8')
    return dest


def main():
    parser = argparse.ArgumentParser(description='本机合成宽表转标准运费核算，不代表 UPS 兼容')
    parser.add_argument('--source', type=Path, required=True, help='wide.csv 与标准配套单据目录')
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--as-of', type=lambda x: day(x).isoformat(), required=True)
    parser.add_argument('--layout', choices=LAYOUTS, required=True, help='H 带表头、N 无表头')
    args = parser.parse_args()
    folder, out = args.source.resolve(), args.out.resolve()
    try:
        dest = convert(folder,out,args.layout)
    except (OSError, UnicodeError, ValueError, csv.Error) as exc:
        print(json.dumps(dict(outcome='BLOCKED',error=str(exc)),ensure_ascii=False),file=sys.stderr)
        return 2
    # Reuse the actual CLI, including its ledger lock, identity checks, report and return codes.
    cmd = [sys.executable,'-X','utf8','-B','-m','haishu','reconcile','--source',str(folder),
           '--invoice',str(dest/'invoice.csv'),'--as-of',args.as_of,'--out',str(out)]
    result = subprocess.run(cmd,cwd=Path(__file__).resolve().parents[1],
                            stdout=subprocess.PIPE,text=True,encoding='utf8')
    if result.stdout:
        report = json.loads(result.stdout)
        report['synthetic_mapping'] = str(dest/'mapping.json')
        print(json.dumps(report,ensure_ascii=False))
    return result.returncode


if __name__ == '__main__':
    sys.exit(main())
