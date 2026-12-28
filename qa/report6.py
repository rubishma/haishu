"""Build a portable HTML report from two complete, matched benchmark6 runs."""
from pathlib import Path
import json
import sys
from compare6 import audit


def build(folder, target):
    folder = Path(folder)
    metrics = json.loads((folder / 'metrics.json').read_text(encoding='utf8'))
    body = {'metrics': metrics}
    keys = []
    for version in ('before', 'after'):
        source = folder / (version + '.jsonl')
        key, actual = audit(source)
        if actual != metrics[version]:
            raise ValueError('Metrics do not match ' + version)
        keys.append(key)
        body[version] = [json.loads(x) for x in source.read_text(encoding='utf8').splitlines()]
    if not metrics['inputs_equal'] or keys[0] != keys[1]:
        raise ValueError('Unmatched input files or environments')
    data = json.dumps(body, ensure_ascii=False, separators=(',', ':')).replace('<', '\\u003c')
    with Path(target).open('x', encoding='utf8', newline='\n') as out:
        out.write(HTML.replace('EMBEDDED_RUNS', data))
    print('PASS two matched runs, 300 request samples, embedded JSON and standalone HTML')


HTML = r'''<!doctype html>
<html lang="zh-CN"><head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; connect-src 'none'; base-uri 'none'; form-action 'none'">
<title>海枢 · 万行账单性能对照</title>
<style>
*{box-sizing:border-box}body{margin:0;color:#143848;background:#f0f4f5;font:15px/1.6 "Microsoft YaHei",system-ui,sans-serif;font-variant-numeric:tabular-nums}
main{width:min(1160px,94%);margin:auto;padding:24px 0 36px}h1,h2,h3,p{margin:0}h1{font-size:clamp(25px,3vw,38px);letter-spacing:.02em}h2{font-size:20px}small,.hint{font-size:13px;color:#516c77}.row{display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap}
header{padding:0 2px 18px}header b{display:flex;gap:11px;align-items:center;font-size:18px}header svg{width:32px;height:32px;color:#007765}
.hero{color:#fff;background:linear-gradient(112deg,#0d3447,#095852);border-radius:20px;padding:26px 30px}.hero p{color:#d5f0ec}.pill{font-size:13px;padding:4px 11px;border-radius:7px;background:#b8f4d8;color:#114d43;font-weight:700}.bad{background:#ffe0bc;color:#813f0f}
.stats{display:grid;grid-template-columns:repeat(4,1fr);gap:16px;margin:23px 0 14px}.metric{border-top:1px solid #ffffff38;padding-top:14px;color:#c4e2e7;font-size:13px}.metric b{display:block;color:white;font:600 clamp(23px,2.4vw,34px)/1.4 "Segoe UI",sans-serif}.hero .hint{color:#c3e8e2}
section,details{background:white;border:1px solid #d8e4e6;border-radius:16px;margin-top:16px;padding:22px 25px;min-width:0}
button,select{font:inherit;color:inherit;border:1px solid #ccdadd;background:#fff;border-radius:7px;padding:7px 12px;cursor:pointer}button:hover,select:hover{border-color:#00836e}button:focus-visible,select:focus-visible{outline:3px solid #267acc;outline-offset:2px}button[aria-pressed=true]{color:white;background:#095958;border-color:#095958}.controls{display:flex;gap:5px;flex-wrap:wrap;font-size:14px}
.heat{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:20px;margin:17px 0}.matrix{display:grid;grid-template-columns:26px repeat(10,minmax(0,1fr));gap:4px;text-align:center;align-items:center;color:#5d747e;font-size:12px}.matrix button{padding:0;height:29px;width:100%;border:0;border-radius:4px;font-size:11px;font-weight:600;letter-spacing:-.3px}.matrix .active{outline:2px solid #123747;outline-offset:1px;z-index:1}
.level0{background:#d1f3e9;color:#165e50}.level1{background:#67d2ba;color:#133d36}.level2{background:#fee3ae;color:#713b11}.level3{background:#a75021;color:white}
h3{display:flex;justify-content:space-between;align-items:center;margin-bottom:6px;font-size:15px}.legend{display:flex;gap:12px;flex-wrap:wrap;margin-top:9px}.legend i{display:inline-block;height:11px;width:11px;border-radius:3px;vertical-align:-1px;margin-right:4px}
#sample{padding:11px 15px;border-left:3px solid #0b927c;background:#f1f7f6;color:#164b4a;font-size:14px;overflow-wrap:anywhere}
table{width:100%;border-collapse:collapse;font-size:14px;text-align:right}td,th{padding:9px 8px;border-bottom:1px solid #e3ebec;white-space:nowrap}th{color:#51717e;font-weight:500}td:first-child,th:first-child{text-align:left}tbody tr:last-child td{border:0}.scroll{overflow:auto;margin-top:10px}
.duo{display:grid;grid-template-columns:minmax(0,1.2fr) minmax(0,1fr);gap:16px}
.bar{display:grid;grid-template-columns:70px minmax(0,1fr) 68px;align-items:center;gap:10px;font-size:13px;margin:6px 0}.bar b{text-align:right}.track{height:16px;display:flex;border-radius:4px;overflow:hidden;background:#eff4f5}.pre{background:#36637e}.read{background:#13a287}.pub{background:#d79938}.gap{margin-top:12px}.callout{margin-top:15px;color:#06675f;font-weight:600;font-size:14px}
summary{cursor:pointer;font-weight:bold;font-size:17px}pre{font:13px/1.6 Consolas,monospace;background:#0d3446;color:#e3f8f4;border-radius:9px;padding:15px;overflow:auto;max-height:420px}footer{margin:18px 0}
@media(max-width:900px){.heat,.duo{grid-template-columns:1fr}.stats{grid-template-columns:repeat(2,minmax(0,1fr))}.duo{gap:0}.hero,section,details{padding:18px}.matrix{gap:3px}}
@media(max-width:540px){main{width:94%;padding-top:12px}.controls button{padding:6px 8px;font-size:13px}.matrix{gap:2px;grid-template-columns:20px repeat(10,minmax(0,1fr))}.matrix button{font-size:9px;height:27px}.stats{gap:9px}.metric{font-size:12px}.hero,section,details{padding:13px}.hint,small{font-size:12px}.bar{grid-template-columns:60px minmax(0,1fr) 56px;gap:6px}.bar b{font-size:12px}h3{font-size:14px}}
</style>
</head><body><main>
<header class="row"><b><svg viewBox="0 0 40 40" stroke="currentColor" fill="none" stroke-width="3" aria-hidden="true"><path d="M3 11 20 2 37 11 20 20Z M3 20 20 29 37 20 M3 29 20 38 37 29"/></svg>海枢　工程验证</b><span class="hint">阶段 06　/　本机合成数据　/　离线回放</span></header>
<div class="hero"><div class="row"><h1>万行账单性能对照</h1><span id="badge" class="pill"></span></div>
<p>每轮 10,000 条收费行 · 8,000 个包裹 · 6,000 个订单 · 同店 10 个独立会话</p>
<div id="stats" class="stats"></div>
<div class="hint">工单详情仅测 GET /api/tickets/{id}，含客户端连接、读取与解析。整张账单读取、其他接口和浏览器渲染不计入该指标。未测真实企业流量。</div></div>
<section><div class="row"><h2>并发请求逐条对照</h2><div class="controls" id="modes"></div></div>
<p class="hint gap" id="rule"></p>
<div class="legend hint"><span><i class="level0"></i>低于 500 ms</span><span><i class="level1"></i>500 至不足 1,000</span><span><i class="level2"></i>1,000 至不足 2,000</span><span><i class="level3"></i>2,000 及以上</span></div>
<div id="heat" class="heat"></div>
<div id="sample" aria-live="polite"></div>
<div class="scroll"><table><thead><tr><th>版本</th><th>请求数</th><th>成功</th><th>HTTP 409</th><th>非预期错误率</th><th>P50 / ms</th><th>P95 / ms</th><th>最大 / ms</th></tr></thead><tbody id="latency"></tbody></table></div>
<p class="hint gap">纵向为轮次，横向为会话序号。方格显示四舍五入后的毫秒数，点击查看精确值。分位数按全部请求的近秩法计算，包含冲突响应。</p>
</section>
<div class="duo"><section><h2>导入链路 · 5 轮</h2><div class="legend hint"><span><i class="pre"></i>上传与预检</span><span><i class="read"></i>读取预检批次</span><span><i class="pub"></i>发布</span><span>同一刻度，单位秒</span></div>
<div id="bars" class="gap"></div><p class="hint gap">计时含排队与响应解析，排除启动、造数、登录及事后核对。每轮导入目标 ≤ 60 秒，另以相同输入重传一次，检查批次复用。</p></section>
<section><div class="row"><h2>其他链路</h2><select id="stat" aria-label="汇总口径"><option value="p50">中位数</option><option value="mean">平均值</option><option value="maximum">最大值</option></select></div>
<div class="scroll"><table><thead><tr><th>耗时 / ms</th><th>优化前</th><th>优化后</th></tr></thead><tbody id="extra"></tbody></table></div>
<p class="hint gap">每项各 5 次，启动单列。首轮含建库，后续轮次数据逐轮累积，未清理操作系统缓存。读取和解码探针独立执行，不直接代表端到端收益。</p>
</section></div>
<section><h2>账务与并发正确性</h2><p class="callout">每张账单原额与应计均为 52,000 美元。80 笔多收、80 笔少收各相差 1 美元，净额为零仍保留 160 张工单。</p>
<p class="hint gap">两组每轮均只有 1 次成功发布，重传复用原批次。每轮 10 人各认领一张，再争抢同一张，共 11 张被认领，留下 11 条认领事件。此处测工单认领，财务核销另行验证。</p></section>
<details id="logs"><summary>查阅原始样本与测试条件</summary>
<div class="row gap"><div class="controls"><select id="version" aria-label="版本"><option value="before">优化前</option><option value="after">优化后</option></select><select id="round" aria-label="轮次"></select><select id="phase" aria-label="日志阶段"></select></div><span id="line" class="hint"></span></div>
<pre id="raw"></pre><p class="hint">按原始 JSONL 行号定位，内容仅重新缩进。全局记录含运行环境与基准摘要，输入记录含每份 CSV 摘要。两次运行的基准脚本摘要、端口、系统标识、各轮种子和原始文件摘要均已核对。</p></details>
<footer class="hint">种子 61228–61232　·　数据来自 before.jsonl、after.jsonl、metrics.json　·　五轮独立测量不能外推更大单批或生产吞吐。</footer>
</main>
<script>
'use strict';
const data=EMBEDDED_RUNS;
const m=data.metrics,versions=['before','after'],nameOf={before:'优化前',after:'优化后'};
const $=id=>document.getElementById(id),node=(tag,text,css)=>{const x=document.createElement(tag);if(text!==undefined)x.textContent=text;if(css)x.className=css;return x};
const fixed=(n,k=3)=>Number(n).toFixed(k),sec=ms=>fixed(ms/1000),pct=(n,k=1)=>fixed(100*n,k)+'%';
const bg=$('badge');bg.textContent=m.after.passed?'优化后通过本机预设门槛':'优化后未通过本机预设门槛';if(!m.after.passed)bg.classList.add('bad');
const b=m.before.detail,a=m.after.detail;
function metric(title,value,foot){const item=node('div',title,'metric');item.append(node('b',value),document.createTextNode(foot));$('stats').append(item)}
metric('详情 1 秒内成功占比',a.percent+'%',b.percent+'% → '+a.percent+'%　目标 ≥ 95%');
metric('详情 P95 · 秒',sec(a.p95),sec(b.p95)+' → '+sec(a.p95));
metric('最慢导入 · 秒',sec(m.after.import.total_ms.maximum),sec(m.before.import.total_ms.maximum)+' → '+sec(m.after.import.total_ms.maximum));
metric('各自认领成功',m.after.distinct.ok+' / '+m.after.distinct.n,'同单争抢另有 '+m.after.compete.conflicts+' 次预期冲突');
const labels={detail:'工单详情',distinct:'各自认领',compete:'同单争抢'};
const rules={detail:'五轮共 50 次，要求至少 95% 在 1,000 ms 内成功。失败请求保留在分母。',distinct:'每轮 10 个账号并发认领 10 张不同工单，要求全部成功。此项未设置 1 秒门槛。',compete:'每轮 10 个账号同时认领同一版本，预期 1 次成功、9 次 409。颜色表示耗时，冲突不计入非预期错误。'};
let selected='detail';
function cellRow(id,fields){const tr=node('tr');fields.forEach(v=>tr.append(node('td',v)));$(id).append(tr)}
function trace(v,r,k){$('version').value=v;$('round').value=r;phases(k)}
function chart(phase){
 selected=phase;
 $('rule').textContent=rules[phase];$('latency').replaceChildren();$('heat').replaceChildren();
 for(const x of $('modes').children)x.setAttribute('aria-pressed',String(x.dataset.phase===phase));
 for(const v of versions){
  const summary=m[v][phase],pane=node('div'),matrix=node('div',undefined,'matrix');
  const caption=phase==='detail'?summary.under_1s+' / '+summary.n+' 在 1 秒内成功':summary.ok+' 成功 · '+summary.conflicts+' 冲突';
  const heading=node('h3',nameOf[v]);heading.append(node('small',caption));pane.append(heading,matrix);
  matrix.append(node('span','轮'));for(let i=1;i<=10;i++)matrix.append(node('span',i));
  for(const entry of data[v].filter(r=>r.phase===phase)){
   matrix.append(node('span',entry.round));
   for(const r of [...entry.requests].sort((x,y)=>x.index-y.index)){
    const btn=node('button',Math.round(r.ms),'level'+(r.ms<500?0:r.ms<1000?1:r.ms<2000?2:3));
    const text=nameOf[v]+' · '+labels[phase]+' · 第 '+entry.round+' 轮 · 会话 '+(r.index+1)+'（index '+r.index+'） · '+fixed(r.ms)+' ms · HTTP '+r.code+' · '+(r.ok?'成功':r.code===409&&phase==='compete'?'预期冲突':'非预期失败');
    btn.title=text;btn.setAttribute('aria-label',text);
    btn.onclick=()=>{for(const x of document.querySelectorAll('.matrix .active'))x.classList.remove('active');btn.classList.add('active');$('sample').textContent=text;trace(v,entry.round,phase)};
    matrix.append(btn)
   }
  }
  $('heat').append(pane);
  cellRow('latency',[nameOf[v],summary.n,summary.ok,summary.conflicts,pct(summary.unexpected/summary.n),fixed(summary.p50),fixed(summary.p95),fixed(summary.maximum)])
 }
 $('heat').querySelector('.matrix button').click()
}
for(const [k,label] of Object.entries(labels)){let x=node('button',label);x.dataset.phase=k;x.onclick=()=>chart(k);$('modes').append(x)}
const max=Math.max(...versions.map(v=>m[v].import.total_ms.maximum));
for(let i=1;i<=5;i++){
 const group=node('div',undefined,'gap');
 for(const v of versions){
  const row=data[v].find(r=>r.phase==='import'&&r.round===i);
  const p=node('div',undefined,'bar'),track=node('div',undefined,'track');
  for(const [field,cls,title] of [['preview_ms','pre','预检'],['batch_ms','read','批次'],['publish_ms','pub','发布']]){
   const bar=node('div',undefined,cls);bar.style.width=row[field]/max*100+'%';bar.title=title+' '+fixed(row[field])+' ms';track.append(bar)
  }
  p.append(node('span',i+' · '+nameOf[v]),track,node('b',sec(row.total_ms)));group.append(p)
 }
 $('bars').append(group)
}
function extra(){
 const key=$('stat').value;$('extra').replaceChildren();
 for(const [label,phase,field] of [['启动','start','ms'],['导入合计','import','total_ms'],['读取预检批次','import','batch_ms'],['相同输入重传','replay','ms'],['工作台接口','desk','ms'],['辅助说明接口','assist','ms'],['整批取数探针','whole','fetch_ms'],['整批解码探针','whole','decode_ms'],['候选取数探针','slice','fetch_ms'],['候选解码探针','slice','decode_ms']]){
  cellRow('extra',[label,...versions.map(v=>fixed(m[v][phase][field][key]))])
 }
}
$('stat').onchange=extra;extra();
const names={setup:'环境与版本',start:'启动',input:'输入和摘要',import:'导入',replay:'重传与账务',desk:'工作台',assist:'说明',...labels,check:'认领审计',whole:'整批探针',slice:'候选探针',stop:'停止',complete:'运行结束'};
for(let i=0;i<=5;i++)$('round').add(new Option(i?'第 '+i+' 轮':'全局',i));
function log(){
 const v=$('version').value,i=Number($('phase').value);
 $('line').textContent=v+'.jsonl · 第 '+(i+1)+' 行';
 $('raw').textContent=JSON.stringify(data[v][i],null,2)
}
function phases(preferred){
 const v=$('version').value,r=Number($('round').value),s=$('phase');s.replaceChildren();
 data[v].forEach((row,i)=>{if(row.round===r){const key=row.projection||row.phase;s.add(new Option(names[key]||key,i,false,key===preferred))}});log()
}
$('version').onchange=log;$('round').onchange=()=>phases(selected);$('phase').onchange=log;
chart('detail')
</script></body></html>
'''

if __name__ == '__main__':
    build(*sys.argv[1:])
