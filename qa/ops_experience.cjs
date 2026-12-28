// Run only against a fresh local qaopsui. No publication, credentials in logs or external calls.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const crypto = require('node:crypto');
const {chromium} = require('playwright');

const instance='qaopsui', origin='http://127.0.0.1:8894';
const root=path.resolve(__dirname,'..');
assert.equal(process.argv.length,3,'node qa/ops_experience.cjs OUTPUT_DIRECTORY');
const out=path.resolve(process.argv[2]);
fs.mkdirSync(out,{recursive:true});
const artifact=name=>{
  const file=path.join(out,name);
  assert(!fs.existsSync(file),'output already exists');
  return file;
};
const log=artifact('operator.jsonl');
const record=(event,data={})=>{
  const line=JSON.stringify({utc:new Date().toISOString(),event,...data});
  fs.appendFileSync(log,line+'\n');
  console.log(line);
};
let step='launch';
(async()=>{
  const browser=await chromium.launch({channel:'msedge',headless:true});
  let resume;
  try{
    const page=await browser.newPage({viewport:{width:1440,height:940},acceptDownloads:true,
      serviceWorkers:'block'});
    page.setDefaultTimeout(20000);
    const errors=[], writes=[];
    let simulate=false, disrupted=0;
    const release=new Promise(resolve=>{resume=resolve;});
    page.on('pageerror',e=>errors.push(e.name));
    page.on('response',r=>{
      const pathname=new URL(r.url()).pathname;
      if(r.status()>=400 && !(pathname==='/api/me' && r.status()===401))errors.push(r.status());
    });
    await page.route('**/*',async route=>{
      const request=route.request(), url=new URL(request.url());
      const allowed=['/api/login','/api/logout','/api/tasks'];
      if(url.origin!==origin || (request.method()!=='GET' &&
         !(request.method()==='POST' && allowed.includes(url.pathname) && !writes.includes(url.pathname)))){
        errors.push('unexpected request');
        return route.abort();
      }
      if(request.method()==='POST')writes.push(url.pathname);
      if(simulate && url.pathname==='/api/desk/page' && url.searchParams.get('q')==='OPS-NOMATCH'){
        simulate=false;
        await Promise.race([release,new Promise(resolve=>{const t=setTimeout(resolve,7000);t.unref();})]);
        disrupted++;
        return route.abort('failed');
      }
      return route.continue();
    });
    const button=name=>page.getByRole('button',{name,exact:true}).first();
    const response=pathname=>page.waitForResponse(r=>new URL(r.url()).pathname===pathname);
    const capture=async name=>{
      assert.equal(await page.locator('[name=password]').count(),0);
      await page.screenshot({path:artifact(name+'.png')});
      const size=await page.evaluate(()=>({width:innerWidth,scrollWidth:document.documentElement.scrollWidth}));
      record('screen',{file:name+'.png',...size,overflow:size.scrollWidth>size.width+1});
    };
    const closeNotice=async()=>{
      const close=button('关闭提示');
      if(await close.isVisible())await close.click();
    };
    step='instance';
    const health=await page.goto(origin+'/health');
    assert.equal((await health.json()).instance,instance);
    record('start',{instance,edge:browser.version(),synthetic:true});
    step='login';
    await page.goto(origin);
    await page.locator('[name=password]').waitFor();
    assert.equal(await page.inputValue('[name=password]'),'');
    await page.getByText('runs/'+instance+'/登录说明.txt',{exact:true}).waitFor();
    await page.screenshot({path:artifact('01-login.png'),mask:[page.locator('[name=password]')]});
    const password=JSON.parse(fs.readFileSync(path.join(root,'runs',instance,'accounts.json'),'utf8')).clerk;
    await page.fill('[name=name]','clerk');
    await page.fill('[name=password]',password);
    const [initial]=await Promise.all([response('/api/desk/page'),button('登录工作台').click()]);
    assert.equal((await initial.json()).total,0);
    step='empty';
    await page.locator('#ticket-results').getByText(/暂无工单|尚无工单|还没有工单/).waitFor();
    await capture('02-empty');
    const nav=name=>page.locator('nav').getByRole('button',{name,exact:true}).click();
    const [summary]=await Promise.all([response('/api/desk'),nav('批次记录')]);
    assert.equal((await summary.json()).batches.length,0);
    await nav('工单台');
    const query=page.locator('input[aria-label="搜索"]');
    await query.waitFor();
    record('empty',{batches:0,tickets:0});
    step='loading';
    simulate=true;
    await Promise.all([page.waitForRequest(r=>new URL(r.url()).searchParams.get('q')==='OPS-NOMATCH'),
                       query.fill('OPS-NOMATCH')]);
    await page.locator('#ticket-results[aria-busy=true]').waitFor();
    await capture('03-loading');
    resume();
    step='connection-error';
    await button('重新查询').waitFor();
    await page.locator('#message.error').waitFor();
    assert.equal(disrupted,1);
    await capture('04-interrupted');
    record('failed-read',{simulation:'aborted one local list GET',disrupted,
      advice:await page.locator('#message').innerText()});
    step='recovery';
    const [retried]=await Promise.all([response('/api/desk/page'),button('重新查询').click()]);
    assert.equal(new URL(retried.url()).searchParams.get('q'),'OPS-NOMATCH');
    assert.equal((await retried.json()).total,0);
    await page.locator('#ticket-results:not([aria-busy]) .ticket-pager').waitFor();
    assert.equal(await query.inputValue(),'OPS-NOMATCH');
    assert.equal(await button('重新查询').count(),0);
    await capture('05-recovered');
    record('recovered',{status:retried.status(),filterRetained:true,
      staleError:await page.locator('#message.error').isVisible(),
      advice:await page.locator('#message').innerText()});
    assert(!await page.locator('#message.error').isVisible(),'stale outage warning after recovery');
    await closeNotice();
    await Promise.all([response('/api/desk/page'),button('重置筛选').click()]);
    await page.locator('#ticket-results:not([aria-busy]) .ticket-pager').waitFor();
    assert.equal(await query.inputValue(),'');
    step='import';
    await nav('导入单据');
    await page.fill('input[name=as_of]','2026-12-07');
    await button('预检所选文件').click();
    await page.locator('#message.error').waitFor();
    assert(!writes.includes('/api/tasks'));
    await capture('06-validation');
    await closeNotice();
    const [accepted]=await Promise.all([response('/api/tasks'),button('预检模拟样本').click()]);
    const task=(await accepted.json()).id;
    assert(task>0);
    await button('发布批次').waitFor();
    await page.locator('#content h1').filter({hasText:'INV11'}).waitFor();
    const amounts=await page.locator('.metric b').allTextContents();
    assert.deepEqual(amounts,['$20.00','$14.00','$6.00','$4.00']);
    await capture('07-preview');
    record('preview',{task,asOf:'2026-12-07',amounts});
    await closeNotice();
    step='source';
    const picker=page.locator('select[aria-label="切换原始文件"]');
    await picker.selectOption('controls');
    const source=page.locator('section.card').filter({has:picker});
    await source.getByText('COMPLETE',{exact:true}).waitFor();
    await picker.selectOption('invoice');
    assert.equal(await source.locator('tbody tr').count(),4);
    await source.getByText('NOV-04',{exact:true}).waitFor();
    await source.locator('summary').click();
    await picker.evaluate(e=>e.scrollIntoView({block:'center'}));
    await capture('08-original');
    const [download]=await Promise.all([page.waitForEvent('download'),
      source.getByRole('link',{name:'下载原件',exact:true}).click()]);
    const actual=fs.readFileSync(await download.path());
    const expected=fs.readFileSync(path.join(root,'outputs','第一阶段_v1.0_20261226','复现','单据','invoice.csv'));
    assert(actual.equals(expected));
    record('source',{rows:4,bytes:actual.length,sha256:crypto.createHash('sha256').update(actual).digest('hex')});
    await page.setViewportSize({width:390,height:844});
    await picker.evaluate(e=>e.scrollIntoView({block:'start'}));
    await capture('09-original-390');
    step='logout';
    const [end]=await Promise.all([response('/api/desk'),nav('批次记录')]);
    const final=(await end.json()).batches;
    assert.equal(final.length,1);
    assert.equal(final[0].status,'preview');
    await button('退出登录').click();
    await page.locator('[name=password]').waitFor();
    assert.deepEqual(writes,['/api/login','/api/tasks','/api/logout']);
    assert.deepEqual(errors,[]);
    record('complete',{preview:final[0].id,submitted:1,published:0,disrupted,errors:0});
  }finally{if(resume)resume();await browser.close();}
})().catch(e=>{
  // Do not emit Playwright call logs, login arguments, request bodies or headers.
  record('failure',{step,error:e.name,code:e.code||null});
  process.exitCode=1;
});
