// Edge smoke test. Local synthetic scale_data 10k fixture, already published.
const fs = require('fs'), path = require('path'), assert = require('assert/strict');
const {createHash} = require('crypto');
const {chromium} = require('playwright');
const [name,port,source,cutoff,destination] = process.argv.slice(2);
assert(/^qasize[a-z0-9]{1,24}$/.test(name) && /^\d+$/.test(port) && +port<=65535);
assert(/^\d{4}-\d\d-\d\d$/.test(cutoff));
const fresh = process.argv[7]==='--fresh';
if(fresh)assert(/^qasizeui[a-z0-9]+$/.test(name));
const origin = 'http://127.0.0.1:'+port;
const home = path.resolve(__dirname,'../runs',name);
const names = ['orders','parcels','items','rates','controls','invoice'];
const files = names.map(k=>path.resolve(source,k+'.csv'));
const sha = file=>createHash('sha256').update(fs.readFileSync(file)).digest('hex');
const lines = file=>fs.readFileSync(file,'utf8').replace(/^\uFEFF/,'').trimEnd().split(/\r?\n/);
const raw = lines(files[5]).slice(1);
assert.equal(raw.length,10000);
const invoice = raw[0].split(',')[1];
assert(/^SC10000-\d+$/.test(invoice));
assert.equal(lines(files[4])[1],'AC1,'+invoice+',10000,52000.00,USD,COMPLETE,2026-11-26');
const out = path.resolve(destination);
fs.mkdirSync(out,{recursive:true});
const target = file=>{
  const p=path.join(out,file);
  assert(!fs.existsSync(p),'refuse overwrite: '+file);
  return p;
};
const log=target('scale-edge.jsonl');
const record=(step,data={})=>{
  const line=JSON.stringify({utc:new Date().toISOString(),step,...data});
  fs.appendFileSync(log,line+'\n');
  console.log(line);
};

(async()=>{
  const browser=await chromium.launch({channel:'msedge',headless:true});
  try {
    const page=await browser.newPage({viewport:{width:1440,height:920},acceptDownloads:true});
    page.setDefaultTimeout(45000);
    const errors=[], writes=[];
    page.on('pageerror',e=>errors.push(e.name));
    let interrupted=false, release='';
    await page.route('**/*',route=>{
      const req=route.request(), u=new URL(req.url());
      const allowed=/^\/api\/(login|logout|large(?:\/\d+\/(?:finish|parts\/\w+\.csv\/\d+))?)$/;
      if(u.origin!==origin || (req.method()!=='GET' && !(req.method()==='POST' && (allowed.test(u.pathname)||u.pathname===release)))){
        errors.push('unexpected request '+u.pathname);
        return route.abort();
      }
      if(fresh && !interrupted && u.pathname.endsWith('/parts/items.csv/0')){
        interrupted=true;
        return route.abort('failed');
      }
      if(req.method()==='POST')writes.push(u.pathname);
      return route.continue();
    });
    page.on('response',r=>{
      const p=new URL(r.url()).pathname;
      if(r.status()>=400 && !(p==='/api/me' && r.status()===401))errors.push(p+' '+r.status());
    });
    const response=endpoint=>page.waitForResponse(r=>r.url()===origin+endpoint);
    const button=name=>page.getByRole('button',{name,exact:true}).first();
    const capture=async file=>{
      await page.screenshot({path:target(file+'.png')});
      assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1),'overflow '+file);
    };
    const health=await page.goto(origin+'/health');
    assert.equal((await health.json()).instance,name);
    record('start',{name,port,invoice,cutoff,edge:browser.version()});
    await page.goto(origin);
    await page.fill('[name=name]','clerk');
    await page.fill('[name=password]',JSON.parse(fs.readFileSync(path.join(home,'accounts.json'))).clerk);
    const pageResponse=()=>page.waitForResponse(r=>new URL(r.url()).pathname==='/api/desk/page');
    const [desk]=await Promise.all([pageResponse(),button('登录工作台').click()]);
    const find=async r=>{
      const data=await r.json();
      const matches=data.batches.filter(b=>b.invoice===invoice && b.account==='AC1');
      assert.equal(matches.length,1,'expected an existing, unique synthetic batch');
      const b=matches[0];
      assert.equal(b.status,'active');
      assert.equal(b.as_of,cutoff);
      const jobs=data.tickets.filter(t=>t.batch_id===b.id).map(t=>t.id).sort((a,b)=>a-b);
      assert.equal(new Set(jobs).size,160);
      return {id:b.id,jobs};
    };
    if(fresh){
      const initial=await desk.json();
      assert.equal(initial.total+initial.tickets.length,0);
      const [brief]=await Promise.all([response('/api/desk?summary=true'),
        page.locator('nav').getByRole('button',{name:'批次记录',exact:true}).click()]);
      assert.equal((await brief.json()).batches.length,0);
      const upload=async()=>{
        await page.locator('nav').getByRole('button',{name:'导入单据',exact:true}).click();
        await page.fill('input[name=as_of]',cutoff);
        await page.locator('input[type=file][name=files]').setInputFiles(files);
        await button('分片上传 / 续传').click();
      };
      await upload();
      await page.getByText(/本地服务连接中断/).waitFor();
      const sent=()=>writes.filter(p=>p.includes('/parts/'));
      assert(interrupted && sent().length>0);
      record('interrupted',{accepted:sent().length});
      await Promise.all([pageResponse(),page.reload()]);
      const [preview]=await Promise.all([
        page.waitForResponse(r=>/^\/api\/batches\/\d+$/.test(new URL(r.url()).pathname)),upload()
      ]);
      const b=await preview.json();
      assert.equal(b.status,'preview');
      assert.equal(b.invoice,invoice);
      assert.equal(sent().length,6);
      assert.equal(new Set(sent()).size,6);
      release='/api/batches/'+b.id+'/publish';
      page.once('dialog',dialog=>dialog.accept());
      const [published]=await Promise.all([pageResponse(),button('发布批次').click()]);
      assert.equal((await published.json()).total,160);
      assert.equal(writes.filter(p=>p===release).length,1);
      record('resumed',{parts:sent().length,release:b.id});
      release='';
    }
    // Read all four filtered pages through the same controls as the operator.
    // Only the final batch-detail refresh uses the legacy full desk response.
    const query=page.locator('input[aria-label="搜索"]');
    const paged=async act=>{
      const [r]=await Promise.all([pageResponse(),act()]);
      const body=await r.json();
      await page.locator('#ticket-results:not([aria-busy]) .ticket-pager').waitFor();
      assert.equal(await page.locator('#ticket-results tbody tr').count(),body.tickets.length);
      return body;
    };
    const pages=[], jobs=[];
    for(let i=0;i<4;i++){
      const body=await paged(()=>i?button('下一页').click():query.fill(invoice));
      assert.equal(body.total,160);
      assert.equal(body.tickets.length,i===3?10:50);
      assert(body.tickets.every(t=>t.invoice===invoice));
      assert.equal(await button('下一页').isDisabled(),i===3);
      pages.push(body.tickets);
      jobs.push(...body.tickets.map(t=>t.id));
    }
    assert.equal(new Set(jobs).size,160);
    assert.deepEqual(jobs,[...jobs].sort((a,b)=>b-a));
    const bid=pages[0][0].batch_id;
    assert(pages.flat().every(t=>t.batch_id===bid));
    const before={id:bid,jobs:[...jobs].reverse()};
    await page.setViewportSize({width:390,height:844});
    const previous=await paged(()=>button('上一页').click());
    assert.deepEqual(previous.tickets.map(t=>t.id),pages[2].map(t=>t.id));
    const reloaded=await paged(()=>page.reload());
    assert.equal(await query.inputValue(),invoice);
    assert.deepEqual(reloaded.tickets.map(t=>t.id),pages[2].map(t=>t.id));
    await capture('desk-390');
    await button('查看工单').click();
    await page.locator('#content h1').filter({hasText:'工单 #'+jobs[100]}).waitFor();
    const returned=await paged(()=>page.locator('#content').getByRole('button',{name:'工单台',exact:true}).click());
    assert.equal(returned.tickets[0].id,jobs[100]);
    assert.equal(await page.locator('#ticket-results tbody tr').first().getAttribute('aria-current'),'true');
    const empty=await paged(()=>query.fill('NO-SUCH-BILL-'+invoice));
    assert.equal(empty.total,0);
    assert(await button('上一页').isDisabled());
    const reset=await paged(()=>button('重置筛选').click());
    assert(reset.total>=160 && await button('上一页').isDisabled());
    assert.equal(await query.inputValue(),'');
    record('pagination',{batch:bid,jobs:jobs.length,sizes:pages.map(t=>t.length),selected:jobs[100]});
    record('published',{batch:bid,jobs:before.jobs.length});
    for(const width of [1440,390]){
      await page.setViewportSize({width,height:width===390?844:920});
      await page.locator('nav').getByRole('button',{name:'导入单据',exact:true}).click();
      await page.fill('input[name=as_of]',cutoff);
      await page.locator('input[type=file][name=files]').setInputFiles(files);
      assert.equal(await page.locator('.files .tag').count(),6);
      const submit=button('分片上传 / 续传');
      await submit.scrollIntoViewIfNeeded();
      await capture('select-'+width);
      const start=writes.length;
      const [reply,batchResponse]=await Promise.all([
        response('/api/large'),response('/api/batches/'+bid),submit.click()
      ]);
      const upload=(await reply.json()).id;
      const batch=await batchResponse.json();
      assert.equal(batch.id,bid);
      assert.equal(batch.status,'active');
      assert.equal(batch.invoice,invoice);
      assert.equal(batch.summary.raw_cents,5200000);
      assert.equal(batch.summary.due_cents,5200000);
      for(const [i,k] of names.entries())assert.equal(batch.files[k].sha256,sha(files[i]),k);
      await page.locator('#content h1').filter({hasText:invoice}).waitFor();
      assert.equal(new URL(page.url()).hash,'#batch/'+bid);
      assert.equal(await button('发布批次').count(),0);
      assert.deepEqual((await page.locator('.metric b').allTextContents()).slice(0,2),['$52,000.00','$52,000.00']);
      await capture('batch-'+width);
      const parts=writes.slice(start).filter(p=>p.includes('/parts/')).length;
      record('matched',{width,batch:bid,upload,parts,hashes:names.length});
      if(width===390)assert.equal(parts,0,'replay re-sent completed parts');
    }
    await page.setViewportSize({width:1440,height:920});
    const download=async (label,file)=>{
      const [d]=await Promise.all([page.waitForEvent('download'),page.getByRole('link',{name:label,exact:true}).click()]);
      const dest=target(file);
      await d.saveAs(dest);
      assert.equal(await d.failure(),null);
      return dest;
    };
    await page.locator('select[aria-label="切换原始文件"]').selectOption('invoice');
    const original=await download('下载原件','original-invoice.csv');
    assert.equal(sha(original),sha(files[5]));
    const exported=await download('导出收费行','export.csv');
    // The synthetic generator uses plain ASCII values without embedded quotes or delimiters.
    const content=lines(exported).map(line=>line.replaceAll('"',''));
    assert.equal(content.shift(),'shop,invoice,line,parcel,fee,currency,amount_cents,as_of');
    assert.equal(content.length,raw.length);
    raw.forEach((line,i)=>{
      const [,inv,id,parcel,,fee,amount]=line.split(',');
      assert.equal(content[i],['S1',inv,id,parcel,fee,'USD',amount.replace('.',''),cutoff].join(','));
    });
    record('download',{rows:raw.length,source_sha256:sha(original),export_sha256:sha(exported)});
    const [after]=await Promise.all([response('/api/desk'),button('刷新').click()]);
    assert.deepEqual(await find(after),before);
    await page.locator('#content h1').filter({hasText:invoice}).waitFor();
    await button('退出登录').click();
    await page.locator('[name=password]').waitFor();
    assert.deepEqual(errors,[]);
    record('complete',{batch:bid,jobs:before.jobs.length,publishRequests:writes.filter(p=>p.endsWith('/publish')).length});
  } finally {await browser.close();}
})().catch(e=>{record('failure',{error:e.name,message:e.message.split('\n')[0]});process.exitCode=1;});
