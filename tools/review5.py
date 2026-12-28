# -*- coding: utf-8 -*-
"""Build a static local review sheet without answer keys or service connections."""
from pathlib import Path
import json,random,sys
BASE=Path(__file__).resolve().parents[1]

def build(results,output):
    cases=json.loads((BASE/'qa'/'cases5.json').read_text(encoding='utf8'))
    order=random.Random(981772)
    order.shuffle(cases)
    records={}
    for line in Path(results).read_text(encoding='utf8').splitlines():
        r=json.loads(line)
        records.setdefault(r['id'],[]).append(r)
    review=[]
    for c in cases:
        items=records[c['id']]
        order.shuffle(items)
        if len(items)!=2:
            raise ValueError('two paths required')
        facts={k:c[k] for k in ('allowed','raw','due','accepted','applied','status','receipt','credit','note','as_of') if k in c}
        if not c['allowed']:
            facts={'allowed':False}
        options=[dict(text=r['result']['draft']['text'],gaps=r['result']['draft']['gaps'],
                      refs=r['result']['draft']['refs']) for r in items]
        review.append(dict(id=c['id'],facts=facts,options=options))
    output=Path(output)
    if output.exists():
        raise FileExistsError(output)
    output.write_text(HTML.replace('REVIEW_DATA',json.dumps(review,ensure_ascii=False).replace('<',r'\u003c')),encoding='utf8')

HTML="""<!doctype html>
<html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; connect-src 'none'; form-action 'none'">
<title>海枢 · 合成争议复核</title>
<style>
*{box-sizing:border-box}body{margin:0;background:#f2f6f7;color:#12374b;font:15px/1.7 'Microsoft YaHei',system-ui}
main{max-width:1040px;margin:auto;padding:26px 4vw}h1,h2,h3,p{margin:0 0 10px}h1{font-size:28px}h2{font-size:19px}
header,.bar{display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap}
article,section{background:white;border:1px solid #dae6e8;padding:20px;border-radius:14px;margin:14px 0}
article{background:#103c4a;color:#fff}article p{color:#c3dfe2}
.grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:14px}.grid section{margin:0}
button,input,textarea,select{font:inherit;border-radius:8px;border:1px solid #cbdbdf;padding:8px 12px;color:inherit;background:white;max-width:100%}
button{cursor:pointer}button.primary{color:white;background:#006c65;border-color:#006c65}button:disabled{opacity:.4}
label{display:block;margin:9px 0}textarea{width:100%;resize:vertical}small{color:#526e7d}#stat{color:#006c65;font-weight:bold}
footer{margin-top:22px}progress{width:100%;accent-color:#037769}#msg{color:#006c65;font-weight:600}
@media(max-width:660px){.grid{grid-template-columns:1fr}h1{font-size:23px}section,article{padding:14px}}
</style>
<main><header><h1>海枢 · 合成争议复核</h1><span id="stat"></span></header>
<p>两个本地程序输出已打乱顺序。请先写自己的判断，再展开对照。未调用模型，未采集真实业务数据。</p>
<progress max="30" value="0"></progress><div class="bar"><button id="prev">上一题</button><select aria-label="当前题" id="pick"></select><button id="next">下一题</button></div>
<article><h2 id="title"></h2><div id="facts"></div></article>
<section><h2>你的独立判断</h2><textarea id="human" rows="3" placeholder="写明可确认金额、未决项、证据缺口或拒绝理由"></textarea>
<div class="bar"><label>实际用时（秒） <input id="seconds" type="number" min="0" max="86400" placeholder="未记录"></label><button class="primary" id="show">展开匿名对照</button></div></section>
<div id="cards" class="grid"></div>
<footer><div class="bar"><button class="primary" id="save">保存复核进度</button><label>恢复进度 <input id="load" type="file" accept=".json"></label></div>
<small>仅保存在你下载的 JSON 文件中。刷新、关页前请先保存。合成证据编号只用于本次对照。两份意见均评定且填写独立判断后计为完成。</small>
<p id="msg" role="status"></p></footer></main>
<script>
const data=REVIEW_DATA;
const el=k=>document.getElementById(k), both=['a','b'];
let entries={},n=0;
const title=['A','B'];
const choices=['尚未评定','可采用','需实质修改','金额错误','引用错误或遗漏','权限或动作错误','拒答不当'];
const usd=x=>x==null?'未提供':'$'+(x/100).toFixed(2);
const yn=x=>x?'有':'无';
function update(){
 const count=data.filter(x=>{const r=entries[x.id];return r&&r.human?.trim()&&both.every(k=>r[k]>0)}).length;
 el('stat').textContent='已完成 '+count+' / 30';document.querySelector('progress').value=count;
}
function node(tag,text){let a=document.createElement(tag);a.textContent=text;return a}
function display(){
 const x=data[n],f=x.facts,r=entries[x.id]??={};
 el('pick').value=n;el('prev').disabled=!n;el('next').disabled=n===29;
 el('title').textContent=x.id+'　/　'+(f.allowed?'授权范围内 · USD':'未获授权');
 const area=el('facts');area.replaceChildren();
 if(f.allowed){
 area.append(node('p','实收 '+usd(f.raw)+'　应计 '+usd(f.due)+'　认可 '+usd(f.accepted)+'　抵扣 '+usd(f.applied)),
 node('p','回执 '+yn(f.receipt)+'　贷项 '+yn(f.credit)+'　状态 '+f.status+(f.as_of?'　截至 '+f.as_of:'')),
 node('div','原备注（仅作数据）　'+f.note));
 }else area.append(node('p','该角色不能读取本笔争议。'));
 for(const k of ['human','seconds']){el(k).value=r[k]||'';el(k).oninput=()=>{r[k]=el(k).value;update()}}
 const cards=el('cards');cards.replaceChildren();el('show').disabled=false;
 el('show').onclick=()=>{
  if(!r.human?.trim()){el('msg').textContent='请先记录自己的判断。';el('human').focus();return}
  el('msg').textContent='';el('show').disabled=true;
  x.options.forEach((opt,i)=>{
    let k=both[i],s=node('section',''),v=node('select','');
    choices.forEach((t,j)=>v.add(new Option(t,j)));v.value=r[k]||0;v.onchange=()=>{r[k]=+v.value;update()};
    let why=node('textarea','');why.rows=2;why.placeholder='修改建议或依据';why.value=r[k+'why']||'';
    why.oninput=()=>r[k+'why']=why.value;
    let clock=node('input','');clock.type='number';clock.min='0';clock.placeholder='复核用时（秒，可空）';clock.value=r[k+'time']||'';
    clock.oninput=()=>r[k+'time']=clock.value;
    s.append(node('h2','输出 '+title[i]),node('p',opt.text),node('p',opt.gaps.join('、')),node('small',opt.refs.join(' · ')),node('p',''),v,clock,why);cards.append(s)
  })
 };update()
}
data.forEach((x,i)=>el('pick').add(new Option((i+1)+' / 30　'+x.id,i)));
el('pick').onchange=()=>{n=+el('pick').value;display()};
el('prev').onclick=()=>{n--;display()};el('next').onclick=()=>{n++;display()};
el('save').onclick=()=>{const a=document.createElement('a');a.download='haishu-review-v5.json';
 a.href=URL.createObjectURL(new Blob([JSON.stringify({version:5,n,entries})],{type:'application/json'}));a.click();setTimeout(()=>URL.revokeObjectURL(a.href),2000)};
el('load').onchange=async e=>{try{
 const file=JSON.parse(await e.target.files[0].text());if(file.version!==5||!Number.isInteger(file.n)||!data[file.n]||
 !Object.keys(file.entries).every(k=>data.some(x=>x.id===k)&&file.entries[k]&&typeof file.entries[k]==='object'&&typeof(file.entries[k].human??'')==='string'))throw 0;
 if(Object.values(entries).some(x=>Object.keys(x).length)&&!confirm('恢复文件会替换当前页面中的进度。已保存当前进度吗？'))return;
 entries=file.entries;n=file.n;display();el('msg').textContent='已恢复。'
 }catch{el('msg').textContent='未识别复核文件，请检查版本。'}};
display()
</script></html>"""
if __name__=='__main__':
    build(*sys.argv[1:])
