const {chromium}=require('playwright'),path=require('path'),fs=require('fs'),assert=require('assert/strict');
(async()=>{
 const dir=path.resolve(__dirname,'../runs/qaedge');
 const keys=JSON.parse(fs.readFileSync(path.join(dir,'accounts.json')));
 const b=await chromium.launch({channel:'msedge',headless:true});
 try{
 const p=await b.newPage({viewport:{width:1440,height:940}});
 p.setDefaultTimeout(8500);
 const click=async name=>p.getByRole('button',{name,exact:true}).first().click();
 await p.goto('http://127.0.0.1:8733');
 await p.fill('[name=name]','clerk');
 await p.fill('[name=password]',keys.clerk);
 await click('登录工作台');
 await click('查看工单');
 const tab=()=>p.getByRole('tab',{name:'飞书模拟'}).click();
 await tab();
 const panel=p.locator('#assist-pane');
 await p.selectOption('[name=bridge_scenario]','lost');
 await click('同步到模拟表');
 await p.locator('[data-sync-status=unknown]').waitFor();
 assert.equal(await p.getByRole('button',{name:'同步到模拟表'}).count(),0);
 await panel.screenshot({path:path.join(dir,'unknown5.png')});
 await p.reload();
 await tab();
 await p.locator('[data-sync-status=unknown]').waitFor();
 await click('回查结果');
 await p.locator('[data-sync-status=linked]').waitFor();
 assert.deepEqual((await p.locator('.assist-counts dd').allTextContents()).slice(0,2),['1','1']);
 await click('退出登录');
 await p.locator('[name=password]').waitFor();
 console.log('PASS Edge lost reply, push control removed, persisted through reload, one row one write');
 }finally{await b.close()}
})().catch(e=>{console.error(e.message);process.exitCode=1});
