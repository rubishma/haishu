const fs=require('fs'),path=require('path'), assert=require('assert/strict');
const {chromium}=require('playwright');
const [name,port]=process.argv.slice(2);
assert(/^qap[a-f0-9]{8}$/.test(name)&&/^\d+$/.test(port));
const url='http://127.0.0.1:'+port;
const home=path.resolve(__dirname,'../runs',name);
(async()=>{
 const browser=await chromium.launch({channel:'msedge',headless:true});
 try{
  const p=await browser.newPage({viewport:{width:1440,height:900}});
  const errors=[];
  p.on('pageerror',e=>errors.push(e.message));
  p.setDefaultTimeout(18000);
  await p.route('**/*',r=>new URL(r.request().url()).origin===url?r.continue():r.abort());
  const info=await p.goto(url+'/health');
  assert.equal((await info.json()).instance,name);
  const click=s=>p.getByRole('button',{name:s,exact:true}).first().click();
  await p.goto(url);
  await p.fill('[name=name]','clerk');
  await p.fill('[name=password]',JSON.parse(fs.readFileSync(path.join(home,'accounts.json'))).clerk);
  await click('登录工作台');
  await p.fill('input[aria-label="搜索"]','EXCESS');
  await click('查看工单');
  const panel=p.locator('#assist-pane');
  await panel.locator('.assist-text').waitFor();
  await panel.locator('summary').first().click();
  const group=panel.locator('.assist-fact').filter({hasText:'账单原额'}).first();
  const number=group.locator('input');
  assert.equal(await number.getAttribute('max'),'501');
  assert.equal(await group.locator('[data-ref]').count(),20);
  await group.getByText('下页',{exact:true}).click();
  assert.equal(await number.inputValue(),'2');
  await number.fill('500');await number.press('Enter');await number.blur();
  await group.locator('[data-ref="invoice.csv:10001"]').click();
  await panel.locator('.assist-source').getByText('L10000',{exact:true}).waitFor();
  await group.getByText('下页',{exact:true}).click();
  assert.equal(await group.locator('[data-ref]').count(),1);
  await group.locator('[data-ref^="controls.csv:"]').click();
  await panel.locator('.assist-source').getByText('52000.00',{exact:true}).waitFor();
  for(const width of [1440,390]){
    await p.setViewportSize({width,height:880});
    await group.evaluate(el=>el.scrollIntoView({block:'center'}));
    await p.screenshot({path:path.join(home,'references-'+width+'.png')});
    assert(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1),'overflow '+width);
  }
  await click('退出登录');
  await p.locator('[name=password]').waitFor();
  assert.deepEqual(errors,[]);
  console.log('PASS Edge 10001 references, 20 per page, page 2 / 500 L10000 / 501 control 52000.00, 1440/390');
 }finally{await browser.close()}
})().catch(e=>{console.error(e.message);process.exitCode=1});
