const fs=require('fs'),path=require('path'),assert=require('assert/strict');
const {chromium}=require('playwright');
const name=process.argv[2],port=Number(process.argv[3]);
assert(/^qa[a-z0-9]+$/.test(name));
const home=path.resolve(__dirname,'../runs',name);
const passwords=JSON.parse(fs.readFileSync(path.join(home,'accounts.json')));
(async()=>{
 const browser=await chromium.launch({channel:'msedge',headless:true});
 try{
 const p=await browser.newPage({viewport:{width:1440,height:930}});
 const errors=[];
 p.on('pageerror',e=>errors.push(e.message));
 const click=name=>p.getByRole('button',{name,exact:true}).first().click();
 p.setDefaultTimeout(8500);
 await p.goto('http://127.0.0.1:'+port);
 await p.fill('[name=name]','manager');
 await p.fill('[name=password]',passwords.manager);
 await click('登录工作台');
 await click('运行监控');
 await p.getByText('在线',{exact:true}).waitFor();
 await click('刷新状态');
 await p.getByText('任务明细',{exact:true}).waitFor();
 assert(!(await p.locator('#content').innerText()).includes('managerS2'));
 await p.screenshot({path:path.join(home,'monitor.png')});
 await p.setViewportSize({width:390,height:844});
 assert(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1));
 await p.screenshot({path:path.join(home,'mobile.png')});
 await click('退出登录');
 await p.locator('[name=password]').waitFor();
 assert.deepEqual(errors,[]);
 console.log('PASS Edge live monitor 1440/390 refresh, scope and logout');
 }finally{await browser.close()}
})().catch(e=>{console.error(e.message);process.exitCode=1});
