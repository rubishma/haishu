const {chromium}=require('playwright'),assert=require('node:assert/strict'),{pathToFileURL}=require('node:url'),path=require('node:path'),fs=require('node:fs')
;(async()=>{
const browser=await chromium.launch({channel:'msedge',headless:true})
try{
for(let width of [1440,390]){
 const page=await browser.newPage({viewport:{width,height:width===390?844:1000}}),errors=[]
 page.on('pageerror',e=>errors.push(e.message))
 page.on('request',r=>{if(!r.url().startsWith('file:')) errors.push(r.url())})
 const start=pathToFileURL(path.resolve(process.argv[2],'index.html')).href
 await page.goto(start)
 const check=async()=>assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth))
 await check()
 const anchors=await page.locator('a').evaluateAll(nodes=>nodes.map(n=>n.getAttribute('href')))
 assert.equal(anchors.length,27)
 for(let link of anchors)assert(fs.existsSync(path.resolve(process.argv[2],link)))
 await page.screenshot({path:'index'+width+'.png',fullPage:true})
 for(let i=0;i<9;i++){
   await page.locator('td:nth-child(3) a').nth(i).click()
   await page.waitForURL(/report.html$/)
   assert.equal(await page.locator('header span').innerText(),['待核实','待核实','待抵扣','待抵扣','部分抵扣','结清','重开','排除','待补证'][i])
   assert.equal(await page.locator('article b').count(),8)
   if(i===4){
     assert.equal(await page.locator('article b').nth(3).innerText(),'$2.00')
     await page.screenshot({path:'report'+width+'.png',fullPage:true})
   }
   await check();await page.goto(start)
 }
 assert.deepEqual(errors,[])
 console.log('PASS Edge '+browser.version()+' '+width+'px, 9 reports, 27 links present, no viewport overflow or external requests')
 await page.close()
}
}finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1})
