// One read-only Edge journey through an isolated restored million-row fixture.
const assert=require('node:assert/strict'),fs=require('fs'),path=require('path');
const {chromium}=require('playwright');
const [instance,port,destination]=process.argv.slice(2);
assert(/^qasizerecover\d+$/.test(instance) && /^\d+$/.test(port));
const origin='http://127.0.0.1:'+port;
fs.mkdirSync(destination,{recursive:true});
const output=path.join(destination,'reopen.jsonl');
assert(!fs.existsSync(output));
function log(step,fields){
  const data={utc:new Date().toISOString(),step,...fields};
  fs.appendFileSync(output,JSON.stringify(data)+'\n');
  console.log(JSON.stringify(data));
}
(async()=>{
  const browser=await chromium.launch({channel:'msedge',headless:true});
  try{
    const page=await browser.newPage({viewport:{width:1440,height:920}});
    page.setDefaultTimeout(60000);
    const errors=[];
    page.on('pageerror',e=>errors.push(e.name));
    await page.route('**/*',route=>{
      const req=route.request(),url=new URL(req.url());
      if(url.origin===origin && (req.method()==='GET'||['/api/login','/api/logout'].includes(url.pathname)))
        return route.continue();
      errors.push(url.pathname);
      return route.abort();
    });
    const heading=text=>page.locator('h1').filter({hasText:text}).waitFor();
    const button=name=>page.getByRole('button',{name,exact:true}).first();
    const measure=async(step,action)=>{
      const start=Date.now();
      await action();
      const ms=Date.now()-start;
      const entries=await page.evaluate(()=>performance.getEntriesByType('resource')
        .filter(e=>e.name.includes('/api/')).map(e=>[new URL(e.name).pathname,e.decodedBodySize]));
      await page.evaluate(()=>performance.clearResourceTimings());
      log(step,{ms,entries});
      await page.screenshot({path:path.join(destination,step+'.png')});
    };
    const health=await page.goto(origin+'/health');
    assert.equal((await health.json()).instance,instance);
    await page.goto(origin);
    await page.fill('[name=name]','clerk');
    await page.fill('[name=password]',JSON.parse(fs.readFileSync(path.join('runs',instance,'accounts.json'))).clerk);
    await measure('desk',async()=>{
      await button('登录工作台').click();
      await heading('异常工单');
      await page.getByText('SC1000000-61227',{exact:true}).first().waitFor();
    });
    await measure('ticket',async()=>{
      const row=page.locator('tr').filter({hasText:'SC1000000-61227'}).first();
      const [evidence]=await Promise.all([
        page.waitForResponse(r=>/\/api\/batches\/\d+\?ticket=/.test(r.url())),
        row.locator('button,a').first().click()
      ]);
      const sample=await evidence.json();
      assert.equal(sample.counts.invoice,1000000);
      assert.equal(sample.results.findings.length,1);
      assert.equal(sample.tables.invoice.length,1);
      assert.equal(sample.tables.parcels.length,1);
      assert.equal(sample.tables.invoice[0].parcel,sample.evidence_parcel);
      assert.equal(sample.tables.parcels[0].parcel,sample.evidence_parcel);
      assert.equal(sample.results.charges[0].row,sample.tables.invoice[0]._row);
      assert.equal(sample.rate_rows[sample.evidence_parcel],2);
      await heading('工单 #');
      await page.getByText(/账单 SC1000000-61227/).first().waitFor();
    });
    await measure('batch',async()=>{
      await page.getByText(/^来源批次 #/).first().click();
      await heading('SC1000000-61227');
      assert.deepEqual((await page.locator('.metric b').allTextContents()).slice(0,2),['$5,200,000.00','$5,200,000.00']);
      assert((await page.locator('.pager').allTextContents()).some(t=>t.includes(' / 16000')));
      assert.equal(await button('发布批次').count(),0);
    });
    await button('退出登录').click();
    await page.locator('[name=password]').waitFor();
    assert.deepEqual(errors,[]);
    log('complete',{edge:browser.version()});
  }finally{await browser.close();}
})().catch(e=>{log('failure',{message:e.message.slice(0,350)});process.exitCode=1;});
