const {chromium}=require('playwright'),assert=require('assert/strict'),path=require('path');
const {pathToFileURL}=require('url');
(async()=>{
 const b=await chromium.launch({channel:'msedge',headless:true});
 try{
 const p=await b.newPage({viewport:{width:1350,height:900}});
 const errors=[];
 p.on('pageerror',e=>errors.push(e.message));
 p.setDefaultTimeout(5500);
 await p.goto(pathToFileURL(path.resolve(process.argv[2])).href);
 assert.deepEqual(errors,[]);
 await p.screenshot({path:path.join(process.argv[3],'review.png')});
 assert.equal(await p.locator('#pick option').count(),30);
 await p.fill('#human','QA 浏览器验收，不计作人工意见');
 await p.click('#show');
 for(const s of await p.locator('section select').all()) await s.selectOption('1');
 assert.equal(await p.innerText('#stat'),'已完成 1 / 30');
 const [download]=await Promise.all([p.waitForEvent('download'),p.click('#save')]);
 await p.reload();
 await p.setInputFiles('#load',await download.path());
 await p.getByText('已恢复。').waitFor();
 assert.equal(await p.innerText('#stat'),'已完成 1 / 30');
 await p.setViewportSize({width:390,height:844});
 await p.click('#show');
 assert(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1));
 await p.click('#next');
 assert.equal(await p.inputValue('#human'),'');
 assert.deepEqual(errors,[]);
 console.log('PASS no-network review page: 30 cases, two ratings, saved progress restored, 390px');
 }finally{await b.close()}
})().catch(e=>{console.error(e.message);process.exitCode=1});
