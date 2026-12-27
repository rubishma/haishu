// Optional Edge + Playwright check on a fresh, local synthetic database.
const fs=require('fs'), path=require('path'), assert=require('assert/strict');
const {chromium}=require('playwright');
const dir=path.resolve(__dirname,'../runs/qaedge'), keys=JSON.parse(fs.readFileSync(path.join(dir,'accounts.json')));
const url='http://127.0.0.1:8733';
(async()=>{
  const browser=await chromium.launch({channel:'msedge',headless:true});
  const p=await browser.newPage({viewport:{width:1440,height:960}});
  const errors=[];
  p.on('pageerror',e=>errors.push(e.message));
  p.on('dialog',d=>d.accept());
  p.on('response',r=>{if(r.status()>=400&& !r.url().endsWith('/api/me'))errors.push(r.url()+' '+r.status())});
  p.setDefaultTimeout(6500);
  const button=name=>p.getByRole('button',{name,exact:true}).first();
  const click=async name=>button(name).click();
  const screenshot=async name=>{
    assert(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1));
    await p.screenshot({path:path.join(dir,name+'.png')});
  };
  const login=async name=>{
    await p.fill('[name=name]',name);
    await p.fill('[name=password]',keys[name]);
    await click('登录工作台');
    await p.getByRole('heading',{name:'异常工单'}).waitFor();
  };
  const enter=async name=>{
    await click('退出登录');
    await login(name);
    await click('查看工单');
  };
  const wait=async s=>p.locator('#content').getByText(s,{exact:true}).first().waitFor();
  try{
    await p.goto(url);
    await button('登录工作台').waitFor();
    await screenshot('login');
    await login('clerk');
    if(process.argv.includes('--inspect')){
      await click('查看工单');
      await wait('核查事项');
      await screenshot('detail');
      await p.setViewportSize({width:390,height:844});
      await screenshot('narrow');
      return;
    }
    await click('导入单据');
    await click('预检模拟样本');
    await button('发布批次').waitFor();
    await p.locator('summary').filter({hasText:'展开适用价卡'}).click();
    assert((await p.locator('#content').innerText()).includes('C1-1/C1-2'));
    await screenshot('import');
    await click('发布批次');
    await button('查看工单').waitFor();
    await screenshot('queue');
    await click('查看工单');
    await click('认领工单');
    await button('提交审核').waitFor();
    await p.fill('textarea[name=note]','核对 NOV-04、价卡和 ACK6。');
    await click('提交审核');
    await wait('待审核');
    await enter('manager');
    await click('批准回执');
    await p.locator('.metric').filter({hasText:'已批准'}).filter({hasText:'$6.00'}).waitFor();
    await enter('finance1');
    await p.selectOption('select[name=credit]','DEC-07');
    await click('确认核销');
    await wait('部分抵扣');
    await screenshot('detail');
    await p.selectOption('select[name=credit]','DEC-08');
    await click('确认核销');
    await wait('已结清');
    await p.locator('select[name=allocation_id]').selectOption({index:1});
    await p.fill('textarea[name=note]','模拟结算单修正，撤销 SET2。');
    await click('撤销核销');
    await wait('部分抵扣');
    await wait('已撤销');
    await p.setViewportSize({width:390,height:844});
    await screenshot('narrow');
    await click('审计日志');
    await p.fill('[aria-label=检索审计]','SET2');
    await p.locator('td').filter({hasText:'模拟结算单修正'}).waitFor();
    await screenshot('audit');
    await click('退出登录');
    await button('登录工作台').waitFor();
    assert.deepEqual(errors,[]);
    console.log('PASS Edge 1440 and 390: import, claim, submit, approve, apply twice, reverse, filter audit, logout');
  }catch(e){
    console.log(errors, (await p.locator('#message').innerText()).slice(0,100));
    throw e;
  }finally{await browser.close()}
})().catch(e=>{console.error(e.message);process.exitCode=1});
