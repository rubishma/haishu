"""Rebuild the local walkthrough from CSV using only the public CLI."""
import argparse
import csv
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime
from html import escape
from uuid import uuid4

ROOT = Path(__file__).resolve().parent
SOURCE = ROOT/'outputs'/'第一阶段_v1.0_20261226'/'复现'/'单据'


def reformat(path, transform):
    with path.open(encoding='utf-8-sig', newline='') as f:
        rows = list(csv.DictReader(f))
    change = transform(rows)
    with path.open('w',encoding='utf-8-sig', newline='') as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(change)


def run(source, target, day, *extra):
    cmd = [sys.executable,'-X','utf8','-B','-m','haishu','reconcile',
           '--source',source,'--out',target,'--as-of',day,*extra]
    res = subprocess.run(cmd,cwd=ROOT,capture_output=True,encoding='utf-8')
    if res.returncode:
        raise RuntimeError(res.stderr or res.stdout)
    path = Path(json.loads(res.stdout)['run_dir'])
    return path, json.loads((path/'batch.json').read_text(encoding='utf-8'))


def showcase(dest):
    dest.mkdir(parents=True,exist_ok=False)
    items = []
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        source = base/'sample'
        shutil.copytree(SOURCE,source)
        def add(title, day, *extra):
            path, meta = run(source,base/'archive',day,*extra)
            folder = dest/('step%02d'%(len(items)+1))
            folder.mkdir()
            for f in ('batch.json','report.html','charges.csv','balances.csv','findings.csv',
                      'rejected.csv','fulfillment.csv'):
                shutil.copyfile(path/f,folder/f)
            items.append((title,folder.name,meta))
        add('一单两包，查第三笔基础费','2026-11-25')
        other = base/'调序后的文件.csv'
        shutil.copyfile(source/'invoice.csv',other)
        reformat(other,lambda rows:rows[::-1])
        add('改名调序后重新导入','2026-11-25','--invoice',other)
        add('月末已确认，尚未抵扣','2026-11-30')
        add('贷项生效，财务尚未核实','2026-12-06')
        add('财务核实第一笔抵扣','2026-12-07')
        add('核实第二笔后结清','2026-12-18')
        (source/'reversals.csv').write_text(
            'reversal,credit,effective,recorded,proof\nU2,DEC-08,2026-12-19,2026-12-19,CANCEL2\n',
            encoding='utf-8-sig')
        add('撤销第二笔，重新跟进','2026-12-19')
        add('独立分支　仓单和更正映射齐备','2026-11-26','--correction',source/'alternative.csv')
        reformat(source/'rates.csv',lambda rows:rows[1:])
        add('独立分支　缺少适用价卡','2026-11-25')
    def money(v):
        return '—' if v is None else f'${v//100}.{v%100:02}'
    lines = []
    for i,(title,folder,meta) in enumerate(items,1):
        s = meta['summary']
        cells = ''.join('<td>'+money(s[k+'_cents'])+'</td>' for k in ('raw','due','confirmed','applied','outstanding'))
        lines.append(f"""<tr><td>{i:02d}</td><td>{meta['as_of'][5:]}</td>
        <td><a href="{folder}/report.html">{escape(title)}</a></td>{cells}
        <td><b>{escape(s['status'])}</b></td><td><a href="{folder}/findings.csv">明细</a>　<a href="{folder}/batch.json">批次</a></td></tr>""")
    page = """<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>海枢　H1001 核算回放</title><style>
body{font:15px/1.7 "Microsoft YaHei",sans-serif;margin:4% auto;width:92%;max-width:1180px;color:#153c49;background:#f4f7f6}
header{background:#123c4a;color:white;border-radius:16px;padding:26px 32px}small{color:#a1e6d6;letter-spacing:1px}
h1{font-size:28px;margin:10px 0}p{margin:8px 0}section{overflow:auto;background:white;border-radius:12px;margin:20px 0}
table{border-collapse:collapse;width:100%;white-space:nowrap;text-align:right;font-variant-numeric:tabular-nums}
td,th{padding:13px 10px;border-bottom:1px solid #deebe9}td:nth-child(3),th:nth-child(3){text-align:left}th{background:#dceeea}
tr:nth-child(5){background:#fff3d9}tr:nth-child(8){border-top:3px solid #a0c9c6}a{color:#006960;text-underline-offset:4px}
footer{font-size:14px;color:#4b6570}@media(max-width:690px){h1{font-size:22px}header{padding:16px}table,tbody{display:block}thead{display:none}tr{display:grid;grid-template-columns:repeat(3,1fr);padding:14px 10px;border-bottom:2px solid #dceeea;gap:8px}td{display:block;text-align:left;border:none;padding:0;white-space:normal;font-size:13px}td:first-child{display:none}td:nth-child(2){grid-area:1/1;font-weight:bold}td:nth-child(3){grid-row:2;grid-column:1/4;font-size:16px;font-weight:bold}td:nth-child(9){grid-column:2/4;grid-row:1;color:#a45616}td:last-child{grid-column:1/4}td:nth-child(4):before{content:'原额'}td:nth-child(5):before{content:'应计'}td:nth-child(6):before{content:'已确认'}td:nth-child(7):before{content:'已抵扣'}td:nth-child(8):before{content:'待抵扣'}td:before{display:block;color:#627881;font-size:12px}}
</style><header><small>海枢　 /　 第二阶段　 /　 合成数据</small><h1>H1001 的第三笔基础运费</h1>
<p>点击情形查看当次核查单。前七行是同一笔账的不同截面，最后两行分别验证补发证据和价卡缺失。</p></header>
<section><table><thead><tr><th>序号</th><th>截至</th><th>情形</th><th>原额</th><th>应计</th><th>已确认</th><th>已抵扣</th><th>待抵扣</th><th>状态</th><th>复核资料</th></tr></thead><tbody>"""+''.join(lines)+"""</tbody></table></section>
<footer>日期为 2026 年仓库当地日，金额单位为美元。横线代表尚未确认、缺少依据或不适用。各行不能相加。
<p>页面来自本地命令行输出。可对照每个步骤目录中的原始行映射、出库分配、核销、缺证及批次文件。演练结果不代表企业实际回款。</p></footer></html>"""
    (dest/'index.html').write_text(page,encoding='utf-8')
    return items


if __name__=='__main__':
    parser=argparse.ArgumentParser(description='海枢合成数据回放')
    parser.add_argument('--open',action='store_true',help='在 Windows 默认浏览器打开演练结果')
    args=parser.parse_args()
    dest=ROOT/'runs'/(datetime.now().strftime('%Y%m%d-%H%M%S')+'-'+uuid4().hex[:6])
    showcase(dest)
    print(dest/'index.html')
    if args.open and os.name=='nt':
        os.startfile(dest/'index.html')
