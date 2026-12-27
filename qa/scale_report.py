"""Build the offline run comparison from audited measurements."""
import json
from pathlib import Path
from audit_scale import BASE, audit, lines

PAGE="""<!doctype html>
<html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'">
<title>海枢 · 本机强化复测</title>
<style>
*{box-sizing:border-box}body{margin:0;background:#f4f7f7;color:#123c46;font:16px/1.65 "Microsoft YaHei",sans-serif;font-variant-numeric:tabular-nums}
main{max-width:1140px;margin:auto;padding:28px}header{background:#123c46;color:white}header p{color:#d2e3e5}
h1{font-size:clamp(25px,4vw,39px);line-height:1.3;margin:.5em 0}h2{font-size:20px;margin:0 0 10px}p{margin:8px 0;color:#48616a}
small{color:#83e4c9;letter-spacing:.12em}section{background:white;border:1px solid #d9e5e8;padding:22px;border-radius:12px;margin-bottom:18px}
.pair{display:grid;grid-template-columns:1fr 1fr;gap:18px}
button{font:inherit;padding:6px 12px;border:1px solid #babfc0;background:white;color:#195860;border-radius:7px;cursor:pointer;margin:4px 6px 4px 0}
button[aria-pressed=true]{background:#105e5d;color:white;border-color:#105e5d}
a{color:#07685b}#rail{height:25px;display:flex;overflow:hidden;border-radius:5px;margin:18px 0}
#key{display:flex;gap:12px 25px;flex-wrap:wrap}i{display:inline-block;width:.75em;height:.75em;margin-right:.45em;background:var(--swatch)}
#nums{font-size:21px;font-weight:bold;margin:10px 0;overflow-wrap:anywhere}
#bars div{display:flex;gap:.6em;align-items:center;margin:.5em 0}#bars b{background:var(--swatch);height:12px;border-radius:2px}
#bars em{width:4.5em;font-style:normal}#bars span{white-space:nowrap}
strong{color:#955110}table{width:100%;border-collapse:collapse}td,th{text-align:right;padding:6px 0;border-bottom:1px solid #dee8e9}td:first-child,th:first-child{text-align:left}
@media(max-width:850px){main{padding:16px}.pair{display:block}section{padding:15px}body{font-size:14px}#nums{font-size:18px}button{padding:6px 8px}}
</style>
<header><main><small>海枢　 /　 S0　 /　 2026.12.28</small><h1>从万行到百万行，耗时在哪里？</h1>
<p>Windows 单机回环 · 合成 USD 快照 · 种子 61227 · 未接外部服务</p></main></header>
<main>
<section><h2>分片导入与对账</h2>
<div id="round"></div><div id="choose"></div>
<div id="view" aria-live="polite"><div id="nums"></div><div id="rail"></div><div id="key"></div><p id="checks"></p></div>
<p>横条为四段计时之和。另计数据生成、登录、重放和查验。20,001 行先传一片并重启，上传段只计补片，故障演练单独记录。</p>
<p>首测使用 42b5203，复测使用 1905bed。每档每版一批，共用本机资源。仅保存异常关联结果与完整原件。</p></section>
<div class="pair"><section><h2>普通万行入口 · 五轮中位数</h2>
<div id="bars"></div><p id="threshold"></p><p>详情门槛为 50 次中至少 48 次正确且低于 1 秒。观察对象为接口，页面另测。</p></section>
<section><h2>20 会话 · 90 秒</h2><div id="pressure"></div>
<p>同一跟单员，20 个独立会话。每轮齐发 20 次，间隔 1.5 秒，交替读历史和万行批次工单。共四批在库，使用 42b5203。</p>
<p><strong>中间版存在失败记录。</strong> 2d9645c 的重传绕过原重试流程，另有一次 10 会话详情仅 47/50 低于 1 秒。查看报告中的修复和复测。</p></section></div>
<section><h2>复核范围</h2><p>异常率约 1.6%，按行核对六表输入和异常工单。未验证高异常密度、持续多日或跨机可用性。数据均为合成，金额只用于核算一致性。</p>
<a href="强化报告.md">强化报告</a>　<a href="复验与恢复.md">复验与恢复</a>　<a href="evidence/summary.json">复算指标</a>　<a href="evidence/soak.jsonl">并发原始记录</a></section>
</main>
<script>
const data=__EVIDENCE__, by=id=>document.getElementById(id);
const shades=['#164551','#248e83','#db943c','#756894'];
const fmt=n=>n.toLocaleString('en-US'), sec=ms=>(ms/1000).toFixed(3)+' 秒';
let trial=1,idx=3;
function controls(id,titles,active,set){
  const root=by(id);
  titles.forEach((label,k)=>{
    const b=document.createElement('button');b.textContent=label;b.setAttribute('aria-pressed',String(k===active));
    b.onclick=()=>{set(k);for(const el of root.children)el.setAttribute('aria-pressed',String(el===b));paint()};
    root.append(b)
  });
}
function paint(){
  const s=[data.sizes,data.confirmed][trial][idx],m=s.ms;
  const stages=[['清单',m.manifest],['上传',m.upload],['合并核算',m.finish],['发布',m.publish]];
  const sum=stages.reduce((acc,r)=>acc+r[1],0);
  by('nums').textContent=fmt(s.rows)+' 行　'+fmt(s.jobs)+' 张工单　'+sec(sum);
  by('rail').replaceChildren();by('key').replaceChildren();
  stages.forEach(([name,ms],k)=>{
    const part=document.createElement('div');part.style.width=100*ms/sum+'%';part.style.background=shades[k];by('rail').append(part);
    const label=document.createElement('span');label.innerHTML='<i style="--swatch:'+shades[k]+'"></i>'+name+' '+sec(ms);by('key').append(label);
  });
  by('checks').textContent=(s.bytes/1048576).toFixed(2)+' MiB / '+s.parts+' 片　重放 '+sec(m.replay)+'　导出 '+sec(m.export)+'　独立复算 '+sec(m.oracle)+'　最低可用内存 '+s.low_mib+' MiB';
}
controls('round',['首测','修复版复测'],trial,i=>trial=i);
controls('choose',data.sizes.map(s=>fmt(s.rows)+' 行'),idx,i=>idx=i);paint();
for(const [k,label] of [['replay_ms','重传'],['desk_ms','工作台']]){
 const pair=[data.speed.before[k],data.speed.final[k]];
 pair.forEach((value,i)=>{
   const n=document.createElement('div');
   n.innerHTML='<em>'+label+(i?'后':'前')+'</em><b style="--swatch:'+shades[i]+';width:'+value/Math.max(...pair)*46+'%"></b><span>'+value.toFixed(1)+' ms</span>';
   by('bars').append(n)
 })
}
by('threshold').textContent='修复版工单详情 '+data.detail.under_1s+'/50 低于 1 秒，P95 为 '+data.detail.p95+' 毫秒。两组横条各自按较大值缩放。';
const w=data.soak;
by('pressure').innerHTML='<p><strong>'+w.correct_under_1s+' / '+w.requests+' 低于 1 秒</strong>　错误 '+w.errors+' 次</p><table><tr><th>接口</th><th>请求</th><th>P50 毫秒</th><th>P95 毫秒</th></tr>'+
  Object.entries(w.routes).map(([k,v])=>'<tr><td>'+(k==='detail'?'工单':'历史')+'</td><td>'+v.requests+'</td><td>'+v.p50_ms.toFixed(1)+'</td><td>'+v.p95_ms.toFixed(1)+'</td></tr>').join('')+'</table>';
</script></html>"""

if __name__=='__main__':
    data=audit(BASE)
    detail=lines(BASE/'performance.jsonl')[-1]
    data['detail']={k:detail[k] for k in ('under_1s','p95')}
    html=PAGE.replace('__EVIDENCE__',json.dumps(data,ensure_ascii=False).replace('<',r'\u003c'))
    (BASE.parent/'强化复测.html').write_bytes(html.encode('utf8'))
