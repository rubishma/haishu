const {chromium}=require('playwright'),{pathToFileURL}=require('url'),fs=require('fs'),path=require('path'),assert=require('assert/strict')
const dir=process.argv[2]
;(async()=>{let b=await chromium.launch({headless:true,channel:'msedge'}),output=[]
try{for(let width of [1440,390]){
const p=await b.newPage({viewport:{width,height:width==390?844:950},acceptDownloads:true});p.setDefaultTimeout(3200)
let errors=[];p.on('pageerror',e=>errors.push(e.message));p.on('request',r=>{if(/^http/.test(r.url()))errors.push(r.url())})
await p.goto(pathToFileURL(path.resolve(dir,'01_海枢工作台.html')).href)
const click=k=>p.locator('#'+k).click(),nav=n=>p.locator('nav button').nth(n).click(),match=async x=>assert((await p.locator('body').innerText()).includes(x),x),stat=async v=>assert.equal(await p.locator('.stats b').last().textContent(),v),reset=()=>p.locator('header button').click(),fit=async()=>assert(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth))
await stat('$6.00');await fit();await p.screenshot({path:'ui'+width+'.png',fullPage:true});await p.locator('.link').nth(2).click();await match('Z02')
await p.fill('textarea','模拟复核 <b>');await click('save');await p.fill('textarea',' ');await click('save');await match('请先填写');await nav(1);await click('claim');await click('jump');assert.equal(await p.inputValue('textarea'),'模拟复核 <b>')
await click('submit');await click('back');await click('submit');await click('approve');await click('ack');await stat('$6.00');await fit()
await click('pay');await match('请先核实');await p.check('#checked');await p.fill('#amt','6');await click('pay');await match('未记账');await p.fill('#amt','4');await click('pay');await stat('$2.00');await match('$16.00')
await p.check('#checked');await click('pay');await stat('$0.00');await click('undo');await stat('$2.00');await match('冲回重开');await nav(4);await fit();let down=p.waitForEvent('download');await click('export');assert(fs.readFileSync(await (await down).path(),'utf8').includes('冲回第二笔'))
await reset();await click('wh');await match('待补映射');await stat('$6.00');await click('map');await click('deny');await click('map');await click('exclude');await stat('$0.00');await match('更正为 P03')
await reset();await click('missing');await stat('待核实');await click('restore');await stat('$6.00')
await nav(0);await fit()
for(let [i,m] of ['新增 0','暂停发布','待查版本','整批隔离'].entries()){await p.selectOption('select',String(i));await click('run');await match(m)}
await click('jump');await stat('$6.00');assert.deepEqual(errors,[])
output.push({width,edge:b.version(),pages:5,checks:['fee detail','note blank rejection','assign','return','approve','receipt','no proof block','amount block','partial','close','reverse','export','resend proof','missing rate','4 import previews','no viewport overflow'],errors});console.log('PASS',width)
await p.close()}}finally{await b.close()}
fs.writeFileSync(path.join(dir,'复现','Edge回放.json'),JSON.stringify(output,null,2))})().catch(e=>{console.error(e);process.exitCode=1})