"use strict";

// Local-only companion. Keep one response tied to the open ticket and its displayed version.
function assistPane(t,b){
  if(t.status==='frozen'||t.batch_state==='history'||(!b.active&&b.status!=='active'))return null;
  const ticket=pathTicket(t.id);
  const epoch=app.epoch;
  const writable=isWriter();
  const statuses={idle:'未同步',linked:'已关联',unknown:'待核实',blocked:'已阻止'};
  const modes=[['template','固定模板'],['mock','模拟 AI 拟稿'],['offline','模拟模型离线'],['invalid','模拟引用失效']];
  const scenarios=[['normal','正常响应'],['lost','写入后响应丢失'],['offline','模拟断网'],['limited','请求限流'],['incomplete','回查不完整'],['denied','权限不足']];
  const mode=select('assist_mode',modes,{'aria-label':'说明方式'});
  const scenario=select('bridge_scenario',scenarios,{'aria-label':'同步情景'});
  const memo=h('textarea',{name:'bridge_note',rows:2,maxlength:300,placeholder:'仅保存在本机模拟表中'});
  const draft=h('div',{'aria-live':'polite'});
  const bridge=h('div',{'aria-live':'polite'});
  const badge=h('span','tag');
  const source=h('div',{class:'assist-source',tabindex:-1,hidden:true});
  const feedback=h('div',{'aria-live':'polite'});
  const panels=[h('div',{id:'assist-draft',role:'tabpanel','aria-labelledby':'assist-tab-0'},
      h('div','assist-tools',meta('单据截至 '+b.as_of+' · 工单版本 '+t.version),mode),draft,source),
    h('div',{id:'assist-sync',role:'tabpanel','aria-labelledby':'assist-tab-1',hidden:true},bridge)];
  const tabs=['差异说明','飞书模拟'].map((name,i)=>btn(name,()=>show(i),'assist-tab',{
    id:'assist-tab-'+i,role:'tab','aria-controls':panels[i].id,'aria-selected':String(!i),tabindex:i?-1:0}));
  const refresh=btn([icon('refresh'),'刷新'],()=>load(),'mini ghost',{'aria-label':'刷新辅助信息'});
  const box=h('section',{class:'card assist-pane',id:'assist-pane','aria-label':'工单辅助核查'},
    h('div','assist-head',h('div',{role:'tablist','aria-label':'工单辅助'},tabs),badge,h('div','spacer'),refresh),
    feedback,...panels,meta('仅在本机演练，未连接飞书或 AI 服务。'));
  let sequence=0, dirty=false, latest=null;
  memo.oninput=()=>{dirty=true};
  mode.onchange=()=>load();
  tabs.forEach((tab,i)=>tab.onkeydown=e=>{
    if(!['ArrowLeft','ArrowRight','Home','End'].includes(e.key))return;
    e.preventDefault();
    const next=e.key==='Home'?0:e.key==='End'?1:1-i;
    show(next);tabs[next].focus();
  });
  function show(index){
    panels.forEach((panel,i)=>{
      panel.hidden=i!==index;
      tabs[i].tabIndex=i===index?0:-1;
      tabs[i].setAttribute('aria-selected',String(i===index));
    });
  }
  const rowIndex=new Map();
  function evidenceLink(ref){
    const m=/^([a-z]+)\.csv:(\d+)$/.exec(ref);
    if(!m||!Object.hasOwn(b.tables||{},m[1]))return h('span','tag',text(ref));
    if(!rowIndex.has(m[1]))rowIndex.set(m[1],new Map(b.tables[m[1]].map(r=>[String(r._row),r])));
    const record=rowIndex.get(m[1]).get(m[2]);
    if(!record)return h('span','tag blocked',ref+' · 原行缺失');
    return btn(ref,()=>{
      const close=btn('收起原行',()=>{source.hidden=true},'mini');
      const entries=Object.entries(record).filter(([k])=>k!=='_row');
      source.replaceChildren(h('div','assist-tools',h('strong','',(names[m[1]]||m[1])+' · '+ref),close),
        h('dl','assist-record',entries.map(([k,v])=>h('div','',h('dt','',k),h('dd','',text(v))))));
      source.hidden=false;
      source.focus({preventScroll:true});
      source.scrollIntoView({block:'nearest'});
    },'assist-ref',{'data-ref':ref,'aria-label':'查看原行 '+ref});
  }
  function citations(refs){
    const all=[...new Set(arr(refs))], size=20;
    if(all.length<=size)return h('div','assist-refs',all.map(evidenceLink));
    const pages=Math.ceil(all.length/size), links=h('div','assist-refs');
    const input=h('input',{type:'number',min:1,max:pages,value:1,'aria-label':'引用页码'});
    const prior=btn('上页',()=>page(index-1),'mini');
    const next=btn('下页',()=>page(index+1),'mini');
    let index=1;
    function page(n){
      if(Number.isInteger(n))index=Math.min(pages,Math.max(1,n));
      input.value=index;
      prior.disabled=index===1;
      next.disabled=index===pages;
      links.replaceChildren(...all.slice((index-1)*size,index*size).map(evidenceLink));
    }
    input.onchange=()=>page(input.valueAsNumber);
    page(1);
    return h('div','assist-pages',h('div','assist-tools',meta(all.length+' 条引用'),prior,
      input,meta('/ '+pages),next),links);
  }
  function renderDraft(data){
    const d=data.draft, gaps=arr(d.gaps);
    const fallback=mode.value==='offline'?'模型离线':mode.value==='invalid'?'引用校验未通过':'模拟拟稿不可用';
    const money=Object.fromEntries(data.facts.map(f=>[f.id,f.value]));
    let body=d.text;
    if(d.mode==='mock' && d.verdict==='完整' &&
       ['invoice_raw','invoice_due','raw','due','accepted','applied','open'].every(k=>money[k])){
      const end=d.open_cents===0?'有效核销已覆盖全部认可金额。':
        '尚有 '+money.open+' 未抵扣。请补齐结算凭证，暂不结清。';
      body='账单实收 '+money.invoice_raw+'，按合同应计 '+money.invoice_due+'。本组收费 '+
        money.raw+'，应计 '+money.due+'。已认可 '+money.accepted+'，其中已核实抵扣 '+money.applied+'。'+end;
    }
    draft.replaceChildren();
    if(d.fallback)draft.append(note(fallback+'，已切换到固定模板。','warn'));
    draft.append(h('div','assist-copy',
      h('strong','',d.mode==='mock'?'模拟 AI 草稿':'规则草稿'),
      h('p','assist-text',text(body)),
      gaps.length>0&&h('p','assist-gap','待核实 · '+gaps.join('；'))));
    if(arr(d.refs).length)draft.append(citations([...d.refs,...data.facts.flatMap(f=>f.refs)]));
    if(data.facts.length)draft.append(h('details','assist-facts',
      h('summary','','逐项核对依据（'+data.facts.length+'）'),
      data.facts.map(f=>h('div','assist-fact',h('span','',text(f.label)),h('strong','',text(f.value)),citations(f.refs)))));
  }
  function renderSync(s){
    latest=s;
    const unknown=s.status==='unknown',linked=s.status==='linked';
    const stale=linked&&s.version!==t.version;
    const label=stale?'版本待更新':statuses[s.status]||'待核实';
    badge.textContent=label;
    badge.className='tag '+(unknown||stale?'partial':linked?'closed':s.status==='blocked'?'blocked':'');
    bridge.dataset.syncStatus=s.status;
    bridge.replaceChildren(
      h('dl','assist-counts',[['模拟表记录',s.remote_count],['累计写入',s.writes],['同步版本',s.version]].map(
        ([k,v])=>h('div','',h('dt','',k),h('dd','',text(v))))),
      s.message?note(s.message,unknown||s.status==='blocked'?'warn':''):meta('模拟表只接收本工单的必要字段。'));
    if(unknown)bridge.append(meta('请先回查结果。核实前暂停写入，避免重复创建。'));
    if(stale)bridge.append(meta('当前工单版本 '+t.version+'，模拟表保留了先前版本。'));
    if(writable){
      const controls=h('div','assist-tools',scenario,h('div','row',
        !unknown&&btn('同步到模拟表',()=>send('push'),'primary'),
        btn('回查结果',()=>send('check'),unknown?'primary':'')));
      bridge.append(controls);
    }else bridge.append(meta('当前角色仅可查看。'));
    if(writable&&linked){
      if(!dirty)memo.value=s.note||'';
      bridge.append(field('模拟表人工备注',memo),h('div','assist-tools',
        meta('后续同步保留人工备注。'),btn('保存模拟备注',()=>send('note'),'mini')));
    }else if(s.note)bridge.append(h('strong','','模拟表人工备注'),h('p','assist-memo',s.note));
  }
  function stop(message){
    latest=null;
    draft.replaceChildren();bridge.replaceChildren();source.hidden=true;badge.textContent='';
    delete bridge.dataset.syncStatus;
    feedback.replaceChildren(note(row(message,btn('重新打开工单',()=>go('工单台',t.id),'mini')),'warn'));
  }
  function send(op){
    if(!writable||!latest||app.epoch!==epoch||!box.isConnected)return;
    if(latest.status==='unknown'&&op!=='check')return;
    return mutate(async()=>{
      const seq=++sequence;
      const payload={version:t.version};
      if(op==='note')payload.note=memo.value.trim();
      else payload.scenario=scenario.value;
      try{
        const s=await api(ticket+'/bridge/'+op,payload);
        if(seq!==sequence||app.epoch!==epoch)return;
        if(op==='note')dirty=false;
        scenario.value='normal';
        renderSync(s);
      }catch(err){
        if(app.epoch!==epoch)return;
        if(err.status===401)return failure(err);
        stop(err.status?err.message:'请求结果未知，请重新打开工单并回查。');
      }
    });
  }
  async function load(){
    const seq=++sequence;
    latest=null;box.setAttribute('aria-busy','true');
    source.hidden=true;badge.textContent='';
    bridge.replaceChildren();draft.replaceChildren();delete bridge.dataset.syncStatus;
    feedback.replaceChildren(meta('正在核对工单依据…'));
    try{
      const data=await api(ticket+'/assist?mode='+esc(mode.value));
      if(seq!==sequence||app.epoch!==epoch)return;
      if(data.version!==t.version)return stop('工单已更新，请重新读取依据。');
      feedback.replaceChildren();
      renderDraft(data);
      renderSync(data.sync);
    }catch(err){
      if(seq!==sequence||app.epoch!==epoch)return;
      if(err.status===401)return failure(err);
      stop(err.status?err.message:'辅助信息暂不可用，仍可查阅本页原始单据。');
    }finally{
      if(seq===sequence)box.removeAttribute('aria-busy');
    }
  }
  load();
  return box;
}
