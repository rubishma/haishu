// Record only the logged-in synthetic page in a dedicated local Edge context.
const assert=require('assert/strict'),fs=require('fs'),path=require('path');
const {chromium}=require('playwright');
const out=process.argv[2];
assert(out && !fs.existsSync(out));
const url='http://127.0.0.1:8850';
(async()=>{
 const browser=await chromium.launch({channel:'msedge',headless:true});
 try{
  const p=await browser.newPage({viewport:{width:1440,height:900}});
  await p.route('**/*',route=>new URL(route.request().url()).origin===url?route.continue():route.abort());
  const errors=[];
  p.on('pageerror',e=>errors.push(e.message));
  p.setDefaultTimeout(15000);
  const health=await p.goto(url+'/health');
  assert.equal((await health.json()).instance,'phase6');
  const password=JSON.parse(fs.readFileSync(path.join(__dirname,'../runs/phase6/accounts.json'))).clerk;
  await p.goto(url);
  const click=name=>p.getByRole('button',{name,exact:true}).first().click();
  await p.fill('[name=name]','clerk');
  await p.fill('[name=password]',password);
  await click('登录工作台');
  const query=p.locator('[aria-label="搜索"]');
  await query.waitFor();
  const panel=p.locator('#assist-pane'),draft=panel.locator('.assist-text');
  const recorder=await browser.newPage();
  await recorder.evaluate(()=>{
   const c=document.createElement('canvas');c.width=1440;c.height=980;
   const g=c.getContext('2d'), chunks=[];
   const video=new MediaRecorder(c.captureStream(12),{mimeType:'video/webm;codecs=vp8',videoBitsPerSecond:3500000});
   video.ondataavailable=e=>chunks.push(e.data);
   window.finish=()=>new Promise(resolve=>{
    video.onstop=()=>{
     const r=new FileReader();
     r.onload=()=>resolve(r.result.split(',')[1]);
     r.readAsDataURL(new Blob(chunks,{type:'video/webm'}));
    };
    video.stop();
   });
   window.draw=async([src,title])=>{
    const img=new Image();img.src='data:image/jpeg;base64,'+src;await img.decode();
    g.drawImage(img,0,0);g.fillStyle='#0d2738';g.fillRect(0,900,1440,80);
    g.fillStyle='#7be4c7';g.font='bold 23px Microsoft YaHei';g.fillText('海枢   /   本机模拟',36,949);
    g.fillStyle='#fff';g.font='25px Microsoft YaHei';g.fillText(title,300,950);
    if(video.state==='inactive')video.start();
   };
  });
  async function scene(title,seconds){
   assert.equal(await p.locator('input[type=password]').count(),0);
   assert(!(await p.locator('body').innerText()).includes(password));
   const until=Date.now()+seconds*1000;
   do{
    const image=await p.screenshot({type:'jpeg',quality:94});
    await recorder.evaluate(args=>window.draw(args),[image.toString('base64'),title]);
    await p.waitForTimeout(150);
   }while(Date.now()<until);
   console.log(title);
  }
  const focus=()=>panel.evaluate(el=>el.scrollIntoView({block:'start'}));
  await scene('01    两张运费工单，先查 INV11 的重复收费疑点。',3);
  await query.fill('INV11');
  await scene('02    锁定包裹 P02，对照实收与应计。',2.5);
  await click('查看工单');await draft.waitFor();
  assert((await draft.innerText()).includes('$4.00'));
  await p.evaluate(()=>scrollTo(0,0));
  await scene('03    已认可 6 美元。只有入账的贷项才能减少余额。',4);
  await focus();
  await scene('04    已抵扣 4 美元，还有 2 美元待抵扣。查看差异说明和原行。',4);
  await panel.locator('[data-ref^="credits.csv:"]').first().click();
  await panel.locator('.assist-source').getByText('DEC-07',{exact:true}).waitFor();
  await panel.locator('.assist-source').evaluate(el=>el.scrollIntoView({block:'center'}));
  await scene('05    追到 DEC-07 原始贷项。另一笔未核销，不能提前结清。',4);
  await click('收起原行');
  const mode=p.locator('[name=assist_mode]');
  await mode.selectOption('mock');
  await panel.getByText('模拟 AI 草稿',{exact:true}).waitFor();await focus();
  await scene('06    模拟拟稿只使用已授权事实，备注不能改写余额。',3.5);
  await mode.selectOption('invalid');
  await panel.getByText(/已切换到固定模板/).waitFor();
  assert((await draft.innerText()).includes('$2.00'));await focus();
  await scene('07    引用校验失败，退回固定模板，仍显示 2 美元。',3.5);
  await panel.getByRole('tab',{name:'飞书模拟'}).click();await focus();
  await scene('08    飞书模拟仅连接本机。同步结果未知时，先回查再决定是否重试。',3.5);
  await click('工单台');await query.fill('GAP5');await click('查看工单');await draft.waitFor();
  await focus();assert(/缺|补|待核/.test(await panel.innerText()));
  await scene('09    对照 GAP5。缺少认可依据，先补证，不能当作余额为零。',4);
  const data=Buffer.from(await recorder.evaluate(()=>window.finish()),'base64');
  await click('退出登录');await p.locator('[name=password]').waitFor();
  assert.deepEqual(errors,[]);assert(data.length>100000);
  fs.writeFileSync(out,data,{flag:'wx'});
  console.log('PASS local demo recording',data.length);
 }finally{await browser.close()}
})().catch(e=>{console.error(e.message);process.exitCode=1});
