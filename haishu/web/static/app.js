"use strict";
const root = document.querySelector('#app'), message = document.querySelector('#message');
const app = { user:null, csrf:'', screen:'工单台', desk:null, id:null, epoch:0, busy:false, cache:new Map() };
const roles = {clerk:'跟单员',supervisor:'主管',finance:'财务',auditor:'审计员'};
const actions = {sheet_push:'模拟同步',sheet_check:'模拟回查',sheet_note:'模拟表备注',export:'导出收费行',retry:'重新排队',snapshot:'修订快照',carry:'延续工单',replay:'复用批次',create:'创建工单',claim:'认领工单',note:'保存备注',submit:'提交审核',return:'退回补证',approve:'批准回执',exclude:'排除异常',apply:'确认核销',reverse:'撤销核销',publish:'发布批次',preview:'预检单据',login:'登录',logout:'退出'};
const states = {open:'待认领',claimed:'跟进中',submitted:'待审核',approved:'待抵扣',partial:'部分抵扣',closed:'已结清',excluded:'已排除',frozen:'冻结复核',blocked:'发布受阻',preview:'待发布',active:'当前生效',history:'历史版本'};
const labels = {SHARED_PROOF:'结算凭证重复',OVER_CREDIT:'超额待查',CORRECTION_PENDING:'更正待核实',credits:'贷项',receipts:'回执',alternative:'更正映射',reversals:'冲回',BASE:'基础费',REMOTE:'偏远费',OK:'相符',EXCESS:'疑似多收',SHORT:'少收待查',AMBIGUOUS:'关联有歧义',RATE_OVERLAP:'价卡重叠',RATE_MISSING:'缺价卡',ZONE_MISSING:'缺区域依据',UNMATCHED:'无法匹配',CLAUSE_MISSING:'缺条款',CORRECTED:'补发更正',PARCEL:'包裹号',TRACK:'追踪号',UNASSIGNED_CREDIT:'待认领贷项',REVISION_PENDING:'待确认修订',DISPATCHED:'已出库',DISPATCH_LATE:'逾期出库',PARTIAL:'部分出库',NO_DEADLINE:'缺截止时间',CANCELLED:'已取消',VERIFY_WAREHOUSE:'待核实仓单'};
const names = {orders:'订单',parcels:'包裹',items:'订单行分配',rates:'合同价卡',invoice:'运费账单',controls:'控制合计',receipts:'认可回执',credits:'贷项',reversals:'撤销记录',tracking:'追踪历史',alternative:'补发更正'};
const navs = ['工单台','导入单据','批次记录','审计日志','运行监控'];
const icons = {
 '运行监控':'M2 12H7L10 4L14 20L17 12H22',
 '工单台':'M3 4H10V11H3ZM14 4H21V11H14ZM3 15H10V20H3ZM14 15H21V20H14Z',
 '导入单据':'M12 16V3M6 9L12 3 18 9M4 14V21H20V14',
 '批次记录':'M3 7L12 3 21 7 12 11ZM3 12L12 16 21 12M3 17L12 21 21 17',
 '审计日志':'M5 4H19V21H5ZM9 4V2M15 4V2M9 9H15M9 13H15M9 17H13',
 refresh:'M20 4V10H14M4 20V14H10M20 10A8.4 8.4 0 0 0 5 7M4 14A8.4 8.4 0 0 0 19 17',
 logout:'M11 3H4V21H11M8 12H21M16 7L21 12 16 17',
 back:'M20 12H4M11 5L4 12 11 19'
};

// Keep all user and file text out of markup.
function h(tag, attrs, ...children) {
  const node = document.createElement(tag);
  if (typeof attrs==='string') node.className=attrs;
  else for (const [key,value] of Object.entries(attrs||{})) {
    if (key.startsWith('on')) node.addEventListener(key.slice(2),value);
    else if (key==='class') node.className=value;
    else if (value!==false && value!=null) node.setAttribute(key,value===true?'':String(value));
  }
  for (const c of children.flat()) {
    if (c===null || c===undefined || c===false) continue;
    node.append(c instanceof Node?c:document.createTextNode(String(c)));
  }
  return node;
}
function icon(k) {
  const ns='http://www.w3.org/2000/svg', svg=document.createElementNS(ns,'svg'), path=document.createElementNS(ns,'path');
  svg.setAttribute('viewBox','0 0 24 24');svg.setAttribute('class','icon');svg.setAttribute('aria-hidden','true');
  path.setAttribute('d',icons[k]);svg.append(path);return svg;
}
const tpl=id=>document.getElementById(id).content.cloneNode(true);
const text=x=>x==null||x===''?'—':String(x);
const label=x=>Object.hasOwn(labels,x)?labels[x]:text(x);
const val=(x,empty='—')=>x==null||x===''?empty:String(x);
const btn=(title,fn,css='',extra={})=>h('button',{type:'button',class:css,onclick:fn,...extra},title);
const link=(title,fn)=>btn(title,fn,'link');
const card=(title,...stuff)=>h('section','card',title&&h('h2','',title),...stuff);
const row=(...n)=>h('div','row',...n);
const meta=(...n)=>h('p','meta',...n);
const note=(str,css='')=>h('div','notice '+css,str);
const empty=msg=>h('div','empty',msg);
const tag=(key)=>h('span','tag '+(Object.hasOwn(states,key)?key:''),states[key]||text(key));
const field=(title,control)=>h('label','field',h('span','',title),control);
const fmt=x=>x==null?'—':(x<0?'−':'')+'$'+Math.trunc(Math.abs(x)/100).toLocaleString('en-US')+'.'+String(Math.abs(x)%100).padStart(2,'0');
const date=x=>x?new Date(x).toLocaleString('zh-CN',{hour12:false}):'—';
const esc=encodeURIComponent;
const pathBatch=id=>'/api/batches/'+esc(id);
const pathTicket=id=>'/api/tickets/'+esc(id);
const isWriter=()=>['supervisor','clerk'].includes(app.user.role);
function arr(x) {if(Array.isArray(x))return x;try{const y=JSON.parse(x);if(Array.isArray(y))return y;}catch{}return x?[x]:[];}
function select(name,options,attrs={}) {
  return h('select',{name,...attrs},options.map(([value,title])=>h('option',{value},title)));
}
function formTable(headers,items,format,pageSize=30) {
  if(!items.length)return empty('暂无记录');
  const body=h('tbody'), page=h('div','pager');
  const show=(start=0)=>{
    body.replaceChildren(...items.slice(start,start+pageSize).map((item,i)=>h('tr','',format(item,start+i).map((cell,j)=>h('td',{'data-label':headers[j]},cell??'—')))));
    page.replaceChildren();
    if(items.length>pageSize)page.append(btn('上一页',()=>show(start-pageSize),'mini',{disabled:start===0}),text(start+1)+'–'+Math.min(items.length,start+pageSize)+' / '+items.length,btn('下一页',()=>show(start+pageSize),'mini',{disabled:start+pageSize>=items.length}));
  };
  show();
  return h('div','grid-wrap',h('div','scroller',h('table','',h('thead','',h('tr','',headers.map(n=>h('th','',n)))),body)),page);
}
function stats(items) {
  return h('div','stats',items.map(([key,value,sub])=>h('div','metric',h('span','',key),h('b','',value),sub&&meta(sub))));
}
let timer;
function tell(msg,error=false) {
  clearTimeout(timer);message.replaceChildren(msg,btn('×',()=>message.replaceChildren(),'close',{'aria-label':'关闭提示'}));
  message.className=error?'error':'';
  timer=setTimeout(()=>message.replaceChildren(),error?12000:4500);
}
async function api(path,body,token) {
  const headers={Accept:'application/json'};
  const opts={credentials:'same-origin',cache:'no-store',headers};
  if(body!==undefined){
    opts.method='POST';
    headers['X-CSRF']=app.csrf;
    headers['Idempotency-Key']=token||crypto.randomUUID();
    if(body instanceof FormData)opts.body=body;
    else if(body instanceof Blob){headers['Content-Type']='application/octet-stream';opts.body=body;}
    else{headers['Content-Type']='application/json';opts.body=JSON.stringify(body);}
  }
  let r;
  try{r=await fetch(path,opts);}catch{throw new Error('本地服务连接中断。请先刷新并核对操作记录，再决定是否重试。');}
  const data=r.status===204?{}:await r.json().catch(()=>({}));
  if(!r.ok){
    const err=new Error(typeof data.detail==='string'?data.detail:'请求失败，请检查内容或重新登录。');
    err.status=r.status;throw err;
  }
  return data;
}
function failure(e) {
  if(e.status===401 && app.user){loginPage();tell('登录已失效，请重新登录。',true);return;}
  if(e.status===409){
    tell(e.message+' 请先刷新，确认最新记录。',true);
    const region=document.querySelector('#conflict');
    if(region){region.replaceChildren(note(row('当前提交被拒绝，请先核对最新版本。',btn('刷新工单',()=>go(app.screen,app.id),'mini')),'warn'));region.scrollIntoView({block:'nearest'});}
    return;
  }
  tell(e.message,true);
}
async function mutate(task){
  if(app.busy)return;
  app.busy=true;
  root.inert=true;
  root.setAttribute('aria-busy','true');
  try{await task();}catch(e){failure(e);}
  finally{app.busy=false;root.inert=false;root.removeAttribute('aria-busy');}
}
function loginPage(){
  app.list=null;
  history.replaceState(null,'');
  Object.assign(app,{user:null,csrf:'',desk:null,screen:'工单台',id:null});app.epoch++;app.cache.clear();
  const guide=h('code','','runs/当前实例/登录说明.txt');
  api('/health').then(({instance})=>{
    if(/^[a-z0-9]+$/i.test(instance))guide.textContent='runs/'+instance+'/登录说明.txt';
  }).catch(()=>{});
  const name=h('input',{name:'name',required:true,autocomplete:'username',placeholder:'输入本地账号'});
  const pwd=h('input',{name:'password',required:true,type:'password',autocomplete:'current-password',placeholder:'输入密码'});
  const form=h('form',{onsubmit:e=>{
    e.preventDefault();
    mutate(async()=>{
      const res=await api('/api/login',{name:name.value.trim(),password:pwd.value});
      app.user=res.user;app.csrf=res.csrf;pwd.value='';message.replaceChildren();await resumePage();
    });
  }},h('div','overline','海枢工作台'),h('h1','','登录'),meta('使用已分配的模拟账号进入本地工作区。'),
     field('账号',name),field('密码',pwd),h('button',{type:'submit',class:'primary wide'},'登录工作台'),
     h('div','login-tip','演示账号与密码保存在项目目录下',guide));
  root.replaceChildren(h('main','auth',h('div','authbox',
    h('div','pitch',tpl('brand'),h('div','',h('h2','','运费核查与结算'),h('p','','从包裹、价卡到每一笔抵扣。')),tpl('art'),h('small','','本机模拟环境　/　仅限合成单据')),
    form)));
  name.focus();
}
function shell(){
  const u=app.user;
  const nav=h('nav',{'aria-label':'主导航'},navs.filter(n=>n!=='导入单据'||isWriter()).map(n=>btn([icon(n),n],()=>go(n),app.screen===n?'current':'')));
  const content=h('div',{id:'content'},meta('加载中…'));
  root.replaceChildren(h('div','layout',
    h('aside','',tpl('brand'),h('small','nav-label','运费核查'),nav,
      h('div','workspace',h('i',''),h('div','','本地模拟环境',h('small','',u.tenant+' / '+u.shop)))),
    h('main','main',h('header','top',h('strong','',app.screen),h('div','spacer'),
      btn(icon('refresh'),()=>go(app.screen,app.id),'ghost',{'aria-label':'刷新',title:'刷新'}),
      h('span','avatar',u.name.slice(0,1).toUpperCase()),h('div','user',h('strong','',u.name),h('small','',roles[u.role]||u.role)),
      btn(icon('logout'),()=>mutate(async()=>{await api('/api/logout',{});history.replaceState(null,'','#desk');loginPage();}),'ghost',{title:'退出登录','aria-label':'退出登录'})),
      content)));
  return content;
}
async function go(screen,id=null,ready=null) {
  const epoch=++app.epoch;
  Object.assign(app,{screen,id});
  const url=id==null?'#desk':'#'+(screen==='工单台'?'ticket':'batch')+'/'+esc(id);
  if(screen==='工单台' && id!=null)app.list.selected=id;
  saveList(url);
  const content=shell();
  try {
    let desk=null;
    if(screen==='工单台'&&id==null)desk=await api(listUrl());
    else if(screen==='批次记录'&&id!=null)desk=await api('/api/desk');
    else if(screen==='批次记录'||screen==='审计日志')desk=await api('/api/desk?summary=true');
    if(epoch!==app.epoch)return;
    app.desk=desk;
    let page;
    if(screen==='工单台'&&id!=null){
      const data=await api(pathTicket(id));
      const b=await api(pathBatch(data.ticket.batch_id)+'?ticket='+esc(data.ticket.id));
      page=ticketPage(data,b);
    }else if(screen==='批次记录'&&id!=null)page=batchPage(ready||await api(pathBatch(id)));
    else if(screen==='导入单据')page=importPage();
    else if(screen==='批次记录')page=batchList();
    else if(screen==='运行监控')page=opsPage(await api('/api/monitor'));
    else if(screen==='审计日志')page=auditPage(desk.events);
    else page=inbox();
    if(epoch!==app.epoch)return;
    content.replaceChildren(page);window.scrollTo(0,0);
  }catch(e){if(epoch===app.epoch){content.replaceChildren(empty('暂时无法加载，请刷新重试。'));failure(e);}}
}
const heading=(title,sub,...ops)=>h('div','heading',h('div','',h('h1','',title),meta(sub)),row(...ops));
function batchLink(id,title) {return link(title||'查看批次',()=>go('批次记录',id));}
function ticketLink(id,title) {return link(title||'查看工单',()=>go('工单台',id));}
function filters(list,keys,choices,show){
  const query=h('input',{type:'search','aria-label':'搜索',placeholder:'搜索订单、账单行、包裹或经办人'});
  const status=select('status',[['','全部状态'],...choices.map(x=>[x,states[x]||x])],{'aria-label':'按状态筛选'});
  const mine=h('input',{type:'checkbox'});
  const body=h('div','');
  function update(){
    const search=query.value.trim().toLowerCase();
    const rows=list.filter(r=>(!status.value||r.status===status.value)&&(!mine.checked||r.owner===app.user.name)&&keys.some(k=>text(r[k]).toLowerCase().includes(search)));
    body.replaceChildren(show(rows));
  }
  update();query.oninput=update;status.onchange=mine.onchange=update;
  return h('div','',h('div','filters',query,status,keys.includes('owner')&&h('label','check',mine,'只看我认领的')),body);
}
// The breadcrumb stores server cursors, never an inferred row offset.
const ticketLimit=50;
function newList(){
  return {q:'',status:'',mine:false,cursors:[],selected:null};
}
function saveList(url){
  const {tenant,shop,name}=app.user;
  history.replaceState({tenant,shop,name,list:app.list},'',url||location.href);
}
function listUrl(){
  const {q,status,mine,cursors}=app.list;
  const params=new URLSearchParams({limit:ticketLimit});
  if(q.trim())params.set('q',q.trim());
  if(status)params.set('status',status);
  if(mine)params.set('mine','true');
  if(cursors.length)params.set('before',cursors[cursors.length-1]);
  return '/api/desk/page?'+params;
}
function inbox(){
  const epoch=app.epoch, state=app.list;
  const query=h('input',{type:'search','aria-label':'搜索',maxlength:128,
    placeholder:'搜索订单、账单行、包裹或经办人'});
  const status=select('status',[['','全部状态'],...Object.keys(states).slice(0,8).map(k=>[k,states[k]])],
    {'aria-label':'按状态筛选'});
  const mine=h('input',{type:'checkbox'});
  const metrics=h('div',''), body=h('div',{id:'ticket-results'});
  const reset=btn('重置筛选',()=>{query.value='';status.value='';mine.checked=false;filter();},'mini');
  query.value=state.q;status.value=state.status;mine.checked=state.mine;
  let version=0, debounce, readError;
  function show(data){
    const count=(...keys)=>keys.reduce((sum,k)=>sum+(data.stats[k]||0),0);
    metrics.replaceChildren(stats([['等待认领',count('open'),'需要跟单'],['待审核',count('submitted'),'主管复核'],
      ['等待抵扣',count('approved','partial'),'含部分抵扣'],['已结清',count('closed'),'不含已排除']]));
    const previous=state.cursors.length;
    const pager=h('div','pager ticket-pager',
      h('span',{'aria-live':'polite'},'第 '+(previous+1)+' 页 · 共 '+data.total+' 条'),
      btn('上一页',()=>{state.cursors.pop();load();},'mini',{disabled:!previous}),
      btn('下一页',()=>{state.cursors.push(data.next_before);load();},'mini',{disabled:!data.next_before}));
    let table;
    if(data.tickets.length){
      table=formTable(['账单与包裹','费项','核查原因','差额上限','待抵扣','经办人','状态','操作'],
        data.tickets,t=>[h('div','dual',h('b','',t.invoice),h('small','',t.parcel)),label(t.fee),
          label(t.code),fmt(t.cap_cents),fmt(t.outstanding_cents),val(t.owner,'未认领'),tag(t.status),
          ticketLink(t.id)],ticketLimit);
      const selected=data.tickets.findIndex(t=>String(t.id)===String(state.selected));
      if(selected>=0)table.querySelectorAll('tbody tr')[selected].setAttribute('aria-current','true');
    }else{
      table=empty(previous?'本页已无工单，请返回上一页或重置筛选。':
        state.q||state.status||state.mine?'没有符合条件的工单。':'暂无工单。请由跟单员或主管导入并发布账单。');
    }
    body.replaceChildren(pager,table);
    body.removeAttribute('aria-busy');
  }
  function load(delay=0){
    clearTimeout(debounce);
    const revision=++version;
    const current=()=>epoch===app.epoch && version===revision;
    body.setAttribute('aria-busy','true');
    body.replaceChildren(meta('正在查询工单…'));
    saveList();
    debounce=setTimeout(async()=>{
      if(!current())return;
      try{
        const data=await api(listUrl());
        if(!current())return;
        app.desk=data;
        if(readError && readError===message.firstChild)message.replaceChildren();
        show(data);
      }catch(e){
        if(!current())return;
        body.removeAttribute('aria-busy');
        body.replaceChildren(btn('重新查询',()=>load(),'mini'));
        failure(e);
        readError=message.firstChild;
      }
    },delay);
  }
  function filter(delay=0){
    Object.assign(state,{q:query.value,status:status.value,mine:mine.checked,cursors:[],selected:null});
    load(delay);
  }
  query.oninput=()=>filter(180);
  query.onkeydown=e=>{if(e.key==='Enter'&&!e.isComposing)filter();};
  status.onchange=mine.onchange=()=>filter();
  show(app.desk);
  return h('div','',heading('异常工单','按账单行追溯差异，记录每一次处理。',
      isWriter()&&btn('导入单据',()=>go('导入单据'),'primary')),metrics,
      card('全部工单',h('div','filters',query,status,h('label','check',mine,'只看我认领的'),reset),body));
}
function opsPage(m){
  const labels={queued:'排队中',running:'处理中',retry:'等待重试',failed:'未完成',done:'已完成'};
  const attention=m.tasks.filter(t=>t.status==='failed'&&t.http_code===503);
  const counts=m.counts;
  const retry=t=>btn('重新排队',()=>mutate(async()=>{
    if(!confirm('按原凭据重新处理任务 #'+t.id+'？'))return;
    await api('/api/tasks/'+t.id+'/retry',{});
    await go('运行监控');tell('已交给后台进程。');
  }),'mini');
  return h('div','',heading('运行监控','本店导入与发布任务 · '+app.user.tenant+' / '+app.user.shop,
    btn([icon('refresh'),'刷新状态'],()=>go('运行监控'),'primary')),
    stats([['后台进程',m.worker_alive?'在线':'失联',m.heartbeat?'心跳 '+date(m.heartbeat):'尚未上报心跳'],
      ['排队与处理中',counts.queued+counts.running,'最久等待 '+m.oldest_seconds+' 秒'],
      ['等待重试',counts.retry,'未完成 '+counts.failed+' 项'],
      ['余额异常',m.anomalies,'已完成 '+counts.done+' 个任务']]),
    (!m.worker_alive||m.anomalies||m.oldest_seconds>60||attention.length>0)?
      note('需要检查。请核对进程心跳、超时任务和余额，确认原操作结果后再处理。','warn'):null,
    card('最近一次成功发布',h('strong','',m.last_success?date(m.last_success):'尚未发布'),
      meta('心跳只表示执行进程可连接数据库。输入被拒绝后请修正单据。暂时故障最多自动尝试三次，耗尽后由主管重试。')),
    card('任务明细',meta('显示最近更新的 100 项，待人工重试优先。'),
      formTable(['任务','类型','经办人','状态','尝试','更新时间','说明','操作'],m.tasks,r=>
        ['#'+r.id,r.kind==='preview'?'预检':'发布',r.actor,labels[r.status],r.attempts,date(r.updated),
         r.last_error||'—',r.batch_id?batchLink(r.batch_id,'批次 #'+r.batch_id):
         r.status==='failed'&&r.http_code===503&&app.user.role==='supervisor'?retry(r):'—'])));
}
function importPage(){
  const cutoff=h('input',{type:'date',name:'as_of',required:true,value:'2026-12-18'});
  const files=h('input',{type:'file',multiple:true,accept:'.csv',name:'files'});
  const progress=meta('大单用六份完整 USD 模板，基础五表加 rates.csv。每份最多 128 MiB，合计 256 MiB。中断后用原账号、相同日期和原文件续传。');
  const resume=()=>mutate(async()=>{
    const size=1048576, selected=[...files.files], specs={};
    if(selected.map(f=>f.name).sort().join()!=='controls.csv,invoice.csv,items.csv,orders.csv,parcels.csv,rates.csv'||
       selected.some(f=>!f.size||f.size>128*size)||selected.reduce((n,f)=>n+f.size,0)>256*size)
      throw new Error('请核对大单六份 CSV 的名称与容量。');
    const part=(f,i)=>f.slice(i*size,(i+1)*size);
    let total=0,done=0;
    for(const f of selected){
      progress.textContent='正在校验 '+f.name;
      const parts=[];
      for(let i=0;i*size<f.size;i++){
        const hash=await crypto.subtle.digest('SHA-256',await part(f,i).arrayBuffer());
        parts.push([...new Uint8Array(hash)].map(x=>x.toString(16).padStart(2,'0')).join(''));
        total++;
      }
      specs[f.name]={bytes:f.size,parts};
    }
    const init=await api('/api/large',{as_of:cutoff.value,files:specs});
    const path='/api/large/'+init.id, state=await api(path);
    for(const f of selected){
      const seen=new Set(state.received[f.name]);
      for(let i=0;i<specs[f.name].parts.length;i++){
        progress.textContent='已确认 '+done+' / '+total+' 片，正在处理 '+f.name;
        if(!seen.has(i))await api(path+'/parts/'+f.name+'/'+i,part(f,i));
        done++;
      }
    }
    progress.textContent='已收齐 '+done+' 片，正在核算。预检不会发布工单。';
    const result=await api(path+'/finish',{});
    await go('批次记录',result.id);
    tell(state.batch_id?'已定位相同批次。':'大单预检完成，请复核后发布。');
  });
  const list=h('div','files');
  files.onchange=()=>list.replaceChildren(...[...files.files].map(f=>h('span','tag',f.name)));
  const submit=sample=>mutate(async()=>{
    if(!cutoff.reportValidity())return;
    if(!sample&&!files.files.length){tell('请同时选择同一账单的多个 CSV 文件。',true);return;}
    const form=new FormData();form.append('as_of',cutoff.value);
    if(sample)form.append('sample','true');
    else for(const file of files.files)form.append('files',file);
    const q=await api('/api/tasks',form);
    tell('任务 #'+q.id+' 已受理，正在核对单据。');
    let job;
    for(let i=0;i<24;i++){
      await new Promise(r=>setTimeout(r,300));
      job=await api('/api/tasks/'+q.id);
      if(job.status==='failed')throw new Error(job.last_error);
      if(job.status==='done')break;
    }
    if(job.status!=='done'){await go('运行监控');return tell('任务仍在进行，请刷新回查。');}
    const b=await api(pathBatch(job.batch_id));
    await go('批次记录',b.id,b);
    tell(b.active?'已定位生效中的相同批次。':b.blocked?'本批次未通过预检，请核对问题清单。':'预检完成，请复核明细。',b.blocked);
  });
  return h('div','',heading('导入单据','预检只生成批次预览。确认发布后，异常才进入工单台。'),
    h('div','cols',card('选择本地文件',field('核算截至日',cutoff),
     h('div','upload',icon('导入单据'),h('strong','','一次选择完整的一组 CSV 文件'),meta('仅使用脱敏的合成数据。'),files,list),
     btn('预检所选文件',()=>submit(false),'primary'),progress,btn('分片上传 / 续传',resume)),
    h('div','',card('内置样本',h('b','','H1001　两包商品，四行收费'),meta('以当前核算截至日试算模拟账单。不会读取上面选中的文件。'),btn('预检模拟样本',()=>submit(true))),
      card('文件准备',meta('基础单据'),h('code','','orders.csv、parcels.csv、items.csv、invoice.csv、controls.csv'),meta('计价、回执与抵扣'),h('code','','rates.csv、receipts.csv、credits.csv')))));
}
function batchList(){
  return h('div','',heading('批次记录','对照原账单、核算版本和业务截止日期。',isWriter()&&btn('导入单据',()=>go('导入单据'),'primary')),
   card('历史与当前批次',filters(app.desk.batches,['invoice','account','id','as_of'],['preview','active','blocked','history'],rows=>formTable(
   ['账单','账户','截至日','原额','应计','导入时间','状态','操作'],rows,
   b=>[text(b.invoice),text(b.account),b.as_of,fmt(b.summary?.raw_cents),fmt(b.summary?.due_cents),date(b.created),tag(b.status),batchLink(b.id)]))));
}
function timeline(events){
  if(!events?.length)return empty('暂无操作记录');
  return h('div','timeline',events.map(e=>h('div','event',h('strong','',actions[e.action]||text(e.action)),meta(e.actor+'　'+date(e.created)),h('div','',e.detail),e.snapshot?.version!=null&&meta('版本 '+e.snapshot.version+' · '+text(states[e.snapshot.status])+' · 核销 '+fmt(e.snapshot.applied_cents)+' · 待抵扣 '+fmt(e.snapshot.outstanding_cents)))));
}
function auditPage(events){
  const actor=h('input',{type:'search',placeholder:'搜索经办人、动作或说明','aria-label':'检索审计'});
  const body=h('div','');
  actor.oninput=()=>body.replaceChildren(formTable(['时间','经办人','动作','操作说明','关联记录'],events.filter(e=>
    [e.actor,e.action,actions[e.action],e.detail].some(k=>text(k).toLowerCase().includes(actor.value.trim().toLowerCase()))),
    e=>[date(e.created),e.actor,actions[e.action]||text(e.action),text(e.detail),row(e.ticket_id&&ticketLink(e.ticket_id,'工单 '+e.ticket_id),e.batch_id&&batchLink(e.batch_id,'批次 '+e.batch_id))]));
  actor.oninput();
  return h('div','',heading('审计日志','按本地时间显示最近 500 条记录，单个工单可查看完整时间线。'),card('操作记录',h('div','filters',actor),body));
}
function rawTable(b){
  if(b.blocked)return empty('隔离批次仅保留校验结果与摘要，不提供原件下载。');
  const opts=Object.entries(b.files||{}).map(([k,obj])=>[k,(names[k]||k)+'　'+obj.name]);
  if(!opts.length)return empty('未解析出有效文件');
  const picker=select('file',opts,{'aria-label':'切换原始文件'}),content=h('div','');
  picker.value=opts.some(([k])=>k==='invoice')?'invoice':opts[0][0];
  picker.onchange=()=>{
    const k=picker.value, file=b.files[k], records=b.tables[k]||[];
    const cols=Object.keys(records[0]||{}).filter(x=>x!=='_row');
    content.replaceChildren(row(h('a',{href:pathBatch(b.id)+'/files/'+esc(file.name),download:file.name},'下载原件'),meta(file.rows+' 行　'+file.bytes+' 字节')),
      h('details','',h('summary','','文件摘要 SHA-256'),h('code','',file.sha256)),
      formTable(['原行',...cols],records,r=>[r._row,...cols.map(c=>text(r[c]))]));
  };
  picker.onchange();
  return h('div','',picker,content);
}
function evidence(b,t){
  const result=b.results||{}, same=r=>!t||r.parcel===t.parcel;
  const findings=(result.findings||[]).filter(same);
  const charges=(result.charges||[]).filter(c=>same(c)||arr(t?.lines).includes(c.line));
  const orderLines=new Set(charges.flatMap(c=>arr(c.allocations).map(a=>JSON.stringify(a.slice(0,2)))));
  const orderRows=(result.fulfillment||[]).filter(r=>!t||orderLines.has(JSON.stringify([r.order_id,r.item])));
  const refs=new Set(findings.map(f=>b.rate_rows?.[f.parcel]));
  const rates=(b.tables?.rates||[]).filter(v=>refs.has(v._row));
  return h('div','',
    card('逐包核算',meta('单位 USD。按出库日匹配价卡，实收减应计为差额。'),
      b.large&&meta('大单展示异常关联明细，工单页限当前包裹。核对整单请下载原件和导出表。'),
      (!b.large||t)&&findings.length>0&&row(...[...new Set(findings.map(r=>r.parcel+' · 价卡 '+text(r.rate)+' · 区域凭证 '+text(r.zone_proof)+' · 条款 '+text(r.clause)))].map(t=>h('span','tag',t))),
      formTable(['包裹','费项','出库日','实收','应计','差额','判断','账单行'],findings,r=>
       [r.parcel,label(r.fee),r.ship_day,fmt(r.actual_cents),fmt(r.due_cents),fmt(r.delta_cents),label(r.code),arr(r.lines).join('、')]),
      h('details','',h('summary','','展开适用价卡与条款'),
       formTable(['版本','渠道','起始日','截止日（不含）','基础费','偏远费','条款'],rates,r=>[r.version,r.service,r.start,r.stop,r.base,r.remote,r.clause]))),
    card('原始收费与归属',formTable(['原始行','账单行','原包裹','计费包裹','费项','实收','追踪号','关联方式','依据'],charges,r=>
       [r.row,r.line,r.source_parcel,r.parcel,label(r.fee),fmt(r.amount_cents),r.track,label(r.method),val(r.proof,r.rate)])),
    card('履约与仓单',formTable(['订单','明细行','应发','已发','未发','截止时间','状态'],orderRows,r=>
      [r.order_id,r.item,r.required,r.shipped,r.remaining,r.due_at,label(r.status)])),
    card('来源单据',rawTable(b)));
}
function comparison(b){
  const choices=app.desk.batches.filter(x=>x.invoice===b.invoice&&x.account===b.account&&x.id!==b.id&&!x.blocked);
  if(!choices.length)return null;
  const selectId=select('compare',[['','选择对照批次'],...choices.map(r=>[r.id,'#'+r.id+'　'+r.as_of+'　'+(states[r.status]||r.status)])]);
  const result=h('div','');
  selectId.onchange=async()=>{
    const id=selectId.value;
    if(!id)return result.replaceChildren();
    try{
      const old=await api(pathBatch(id));
      if(id!==selectId.value)return;
      const entries=[old,b];
      const groups=entries.map(z=>new Map((z.results?.findings||[]).map(r=>[JSON.stringify([r.parcel,r.fee]),r])));
      const keys=[...new Set(groups.flatMap(g=>[...g.keys()]))];
      result.replaceChildren(meta('只读对照文件试算。未匹配的项目显示横线。'),
        formTable(['批次','截至日','账单原额','应计','试算抵扣','状态'],entries,r=>['#'+r.id,r.as_of,fmt(r.summary?.raw_cents),fmt(r.summary?.due_cents),fmt(r.summary?.applied_cents),r.summary?.status]),
        formTable(['包裹与费项','对照应计','当前应计','对照判断','当前判断'],keys,k=>[JSON.parse(k).map(label).join(' / '),...groups.map(g=>fmt(g.get(k)?.due_cents)),...groups.map(g=>label(g.get(k)?.code))]));
    }catch(e){failure(e);}
  };
  return card('历史对比',field('同账单其他版本',selectId),result);
}
function batchPage(b){
  const s=b.summary||{},issues=arr(b.issues),current=b.active||b.status==='active';
  const canPublish=isWriter()&&!b.blocked&&!current&&b.status==='preview'&&(!b.revision||app.user.role==='supervisor');
  const reason=h('textarea',{name:'note',maxlength:500,placeholder:'记录新证据、修订原因和复核依据'});
  const publish=btn('发布批次',()=>mutate(async()=>{
    if(b.revision&&!reason.value.trim())return tell('请填写修订理由。',true);
    if(!confirm('确认发布批次 #'+b.id+'？发布后请在工单台查看并处理异常。'))return;
    await api(pathBatch(b.id)+'/publish',b.revision?{note:reason.value.trim()}:{});
    app.list=newList();await go('工单台');tell('批次已发布。');
  }),'primary');
  const linked=app.desk.tickets.filter(t=>t.batch_id===b.id);
  return h('div','',btn([icon('back'),'批次记录'],()=>go('批次记录'),'ghost'),
    heading((b.invoice||'预检结果')+'　#'+b.id,'核算截至 '+b.as_of+'　 /　账户 '+text(b.account)+'　 /　版本 '+text(b.version),tag(b.status),['active','history'].includes(b.status)&&h('a',{href:pathBatch(b.id)+'/export',download:'batch-'+b.id+'.csv'},'导出收费行'),canPublish&&publish),
    h('div',{id:'conflict'}),
    b.blocked?note('本批次未通过校验，不能发布。请核对问题清单。','warn'):
      b.status==='history'?note('这是历史批次，仅供查阅。'):b.revision&&note('同号账单修订需要主管填写理由。已有核销记录时，请先处理对应资金。','warn'),
    b.revision&&canPublish&&field('修订理由',reason),
    !b.blocked&&stats([['账单原额',fmt(s.raw_cents)],['合同应计',fmt(s.due_cents)],['已确认（试算）',fmt(s.confirmed_cents)],['已抵扣（试算）',fmt(s.applied_cents)]]),
    !b.blocked&&note('文件试算只反映所选日期的单据，实际核销请查看对应工单。'),
    issues.length>0&&card('问题清单',formTable(['文件','行','判断','说明'],issues,r=>[r.file,r.row,label(r.code),r.detail])),
    linked.length>0&&card('关联工单',b.large?
      formTable(['包裹','费项','工单'],linked,t=>[t.parcel,label(t.fee),ticketLink(t.id,'#'+t.id)]):
      row(...linked.map(t=>ticketLink(t.id,'#'+t.id+'　'+t.parcel+' '+label(t.fee))))),
    comparison(b),b.blocked?card('来源单据',rawTable(b)):evidence(b));
}
function decide(data,b){
  const t=data.ticket, u=app.user, role=u.role, openAlloc=data.allocations.filter(a=>!a.reversed);
  if(!b.active&&b.status!=='active')return note('历史批次只读，所有操作已禁用。');
  if(role==='auditor')return note('审计员仅可查阅记录。');
  const reason=h('textarea',{name:'note',placeholder:'填写跟进记录或处理依据',rows:3,maxlength:500});
  const controls=h('div','controls');
  const add=(type,extra=null,css='')=>{
    const click=()=>mutate(async()=>{
      const payload={version:t.version};
      if(reason.value.trim())payload.note=reason.value.trim();
      if(!payload.note&&['note','return','submit','reverse','exclude'].includes(type))return tell('请先填写处理说明。',true);
      if(extra){
        if(!extra.value)return tell('请选择对应凭据。',true);
        payload[extra.name]=extra.name==='allocation_id'?Number(extra.value):extra.value;
      }
      if(['approve','apply','exclude','reverse'].includes(type)&&!confirm('确认执行“'+actions[type]+'”？'+(extra?'\n'+extra.selectedOptions[0].textContent:'')+'\n系统会保留此次操作记录。'))return;
      await api(pathTicket(t.id)+'/'+type,payload);
      await go('工单台',t.id);tell(actions[type]+'已完成。');
    });
    controls.append(btn(actions[type],click,css));
  };
  if(isWriter()&&t.status==='open')add('claim',null,'primary');
  if(t.status==='claimed'&&t.owner===u.name)add('submit',null,'primary');
  if(role==='supervisor'&&t.status==='submitted'){
    if(t.submitter===u.name)controls.append(note('本人提交的工单不能自行审批，请交其他主管复核。','warn'));
    else{
      if(data.receipts.some(r=>r.amount_cents===t.cap_cents)){
        const sel=select('receipt',data.receipts.filter(r=>r.amount_cents===t.cap_cents).map(r=>[r.receipt,r.receipt+' · '+r.line+' · $'+r.accepted]));
        controls.append(field('认可回执与金额',sel));add('approve',sel,'primary');
      }else controls.append(note('当前没有覆盖全额的有效回执，请核对缺失的证明。','warn'));
      add('return');add('exclude');
    }
  }
  if(role==='finance'){
    if(['approved','partial'].includes(t.status)){
      if(data.credits.length){
        const sel=select('credit',data.credits.map(r=>[r.credit,r.credit+' · '+r.signed_amount+' USD · '+r.settlement]));
        controls.append(field('选择已核实的贷项',sel));add('apply',sel,'primary');
      }else controls.append(note('暂无可用贷项，请查验对应单据。','warn'));
    }
    if(openAlloc.length){
      const sel=select('allocation_id',openAlloc.map(a=>[a.id,a.credit+' · '+fmt(a.amount_cents)]));
      controls.append(field('已核销凭据',sel));add('reverse',sel,'danger');
    }
  }
  add('note');
  return card('处理工单',meta(roles[role]+'　/　提交、退回、排除及撤销须填写说明。'),field('处理说明',reason),controls);
}
function ticketPage(data,b){
  const t=data.ticket;
  return h('div','',btn([icon('back'),'工单台'],()=>go('工单台'),'ghost'),
   heading('工单 #'+t.id+'　'+text(t.parcel)+' '+label(t.fee),'账单 '+text(t.invoice)+'　 /　跟单 '+val(t.owner,'未认领')+'　 /　版本 '+t.version,tag(t.status),btn('复制链接',async()=>{try{await navigator.clipboard.writeText(location.href);tell('已复制工单链接。')}catch{tell('请复制浏览器地址栏中的链接。',true)}},'ghost'),batchLink(t.batch_id,'来源批次 #'+t.batch_id)),
   h('div',{id:'conflict'}),
   stats([['差额上限',fmt(t.cap_cents)],['已批准',fmt(t.confirmed_cents)],['实际核销',fmt(t.applied_cents)],['待抵扣',fmt(t.outstanding_cents)]]),
   h('div','cols ticket',
    h('div','facts',card('核查事项',h('strong','',label(t.code)),h('p','',text(t.reason)),meta('关联行　'+arr(t.lines).join('、')+'　 /　回执 '+text(t.receipt)+'　 /　凭证 '+text(t.proof))),
     assistPane(t,b),
     data.allocations.length>0&&card('实际核销',formTable(['贷项','金额','经办人','凭证','状态'],data.allocations,a=>[a.credit,fmt(a.amount_cents),a.actor,a.proof,a.reversed?'已撤销':'已核销'])),
     evidence(b,t)),
    h('div','actions',decide(data,b),card('跟进时间线',timeline(data.events)))));
}
function resumePage(){
  const saved=history.state, user=app.user;
  app.list=saved?.tenant===user.tenant && saved.shop===user.shop && saved.name===user.name && saved.list
    ?saved.list:newList();
  const m=/^#(ticket|batch)\/(\d+)$/.exec(location.hash);
  return m?go(m[1]==='ticket'?'工单台':'批次记录',m[2]):go('工单台');
}
window.addEventListener('hashchange',()=>{if(app.user)resumePage()});
(async function(){
  try{
    const {user,csrf}=await api('/api/me');
    if(!user)return loginPage();
    Object.assign(app,{user,csrf});await resumePage();
  }catch(e){loginPage();if(e.status!==401)failure(e);}
})();
