const fs=require('fs'),path=require('path'),assert=require('assert/strict');
const {chromium}=require('playwright');
const [name,port]=process.argv.slice(2);
assert(/^qa[a-z0-9]+$/.test(name)&&/^\d+$/.test(port));
const home=path.resolve(__dirname,'../runs',name);
const passwords=JSON.parse(fs.readFileSync(path.join(home,'accounts.json')));
(async()=>{
 const browser=await chromium.launch({channel:'msedge',headless:true});
 try{
 const p=await browser.newPage({viewport:{width:1440,height:960}});
 const errors=[];
 p.on('pageerror',e=>errors.push(e.message));
 const click=name=>p.getByRole('button',{name,exact:true}).first().click();
 p.setDefaultTimeout(9500);
 await p.goto('http://127.0.0.1:'+port);
 await p.fill('[name=name]','clerk');
 await p.fill('[name=password]',passwords.clerk);
 await click('登录工作台');
 await p.fill('input[aria-label="搜索"]','INV11');
 await click('查看工单');
 const panel=p.locator('#assist-pane');
 const mode=p.locator('[name=assist_mode]');
 const text=panel.locator('.assist-text');
 await text.waitFor();
 assert((await text.innerText()).includes('$4.00'));
 await mode.selectOption('mock');
 await panel.getByText('模拟 AI 草稿',{exact:true}).waitFor();
 await panel.locator('[data-ref^="credits.csv:"]').first().click();
 await panel.locator('.assist-source').getByText('DEC-07',{exact:true}).waitFor();
 await panel.screenshot({path:path.join(home,'facts5.png')});
 for(const option of ['invalid','offline']){
   await mode.selectOption(option);
   await panel.getByText(/已切换到固定模板/).waitFor();
   assert((await text.innerText()).includes('$2.00'));
 }
 await panel.getByRole('tab',{name:'飞书模拟'}).click();
 await panel.locator('[data-sync-status=linked]').waitFor();
 await p.selectOption('select[name=bridge_scenario]','limited');
 await click('同步到模拟表');
 await panel.locator('[data-sync-status=blocked]').waitFor();
 await click('回查结果');
 await panel.locator('[data-sync-status=linked]').waitFor();
 await p.fill('[name=bridge_note]','仓库已复核，待补下一笔抵扣凭据。');
 await click('保存模拟备注');
 await panel.getByText(/已保存|备注已/).first().waitFor({timeout:1200}).catch(()=>{});
 await p.reload();
 await panel.getByRole('tab',{name:'飞书模拟'}).click();
 await panel.locator('[data-sync-status=linked]').waitFor();
 assert((await p.inputValue('[name=bridge_note]')).includes('仓库已复核'));
 await p.setViewportSize({width:390,height:844});
 assert(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1));
 await panel.screenshot({path:path.join(home,'sheet5.png')});
 await click('退出登录');
 await p.locator('[name=password]').waitFor();
 assert.deepEqual(errors,[]);
 console.log('PASS Edge connected locally: draft, evidence source, invalid/offline, rate limit, linked, preserved manual note, 1440/390');
 }finally{await browser.close()}
})().catch(e=>{console.error(e.message);process.exitCode=1});
