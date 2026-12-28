// Verify bounded traffic and visible server-side selection in the synthetic 36k desk.
const {chromium}=require('playwright');
const fs=require('fs'),path=require('path'),assert=require('assert/strict');
const origin='http://127.0.0.1:8897',out=process.argv[2];
(async()=>{
  const browser=await chromium.launch({channel:'msedge',headless:true});
  try {
    const p=await browser.newPage({viewport:{width:1440,height:900}});
    p.setDefaultTimeout(12000);
    const bad=[];
    p.on('pageerror',e=>bad.push(e.name));
    await p.route('**/*',route=>{
      const u=new URL(route.request().url());
      if (u.origin!==origin || u.pathname==='/api/desk' ||
          (route.request().method()!=='GET' && !['/api/login','/api/logout'].includes(u.pathname))) {
        bad.push(u.pathname);
        return route.abort();
      }
      return route.continue();
    });
    const health=await p.goto(origin+'/health');
    assert.equal((await health.json()).instance,'qadense01');
    await p.goto(origin);
    const button=name=>p.getByRole('button',{name,exact:true}).first();
    await p.fill('[name=name]','clerk');
    await p.fill('[name=password]',JSON.parse(fs.readFileSync(path.join(__dirname,'../runs/qadense01/accounts.json'))).clerk);
    const first=Date.now();
    const next=async(action,total,page)=>{
      const [response]=await Promise.all([p.waitForResponse(r=>new URL(r.url()).pathname==='/api/desk/page'),action()]);
      const data=await response.json();
      assert.equal(data.total,total);
      assert.equal(data.stats.open,36000);
      const label='第 '+page+' 页 · 共 '+total+' 条';
      await p.getByText(label,{exact:true}).waitFor();
      assert.equal(await p.locator('#ticket-results tbody tr').count(),data.tickets.length);
      console.log(JSON.stringify({label,rows:data.tickets.length,bytes:(await response.body()).length,
        first:data.tickets[0]?.id,elapsed_since_login_ms:Date.now()-first}));
      return data;
    };
    const snap=async width=>{
      await p.setViewportSize({width,height:900});
      assert(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1));
      await p.screenshot({path:path.join(out,'desk-'+width+'.png')});
    };
    const a=await next(()=>button('登录工作台').click(),36000,1);
    await snap(1440);
    const b=await next(()=>button('下一页').click(),36000,2);
    assert.equal(new Set([...a.tickets,...b.tickets].map(t=>t.id)).size,100);
    await snap(390);
    const filtered=await next(()=>p.getByLabel('搜索',{exact:true}).fill('D10000X5000'),5000,1);
    assert(filtered.tickets.every(t=>t.invoice==='D10000X5000'));
    await next(()=>p.getByLabel('只看我认领的').check(),0,1);
    await next(()=>button('重置筛选').click(),36000,1);
    await next(()=>p.getByLabel('按状态筛选').selectOption('closed'),0,1);
    await button('退出登录').click();
    await p.locator('[name=password]').waitFor();
    assert.deepEqual(bad,[]);
    console.log('PASS 36k desk, status/mine, cross-page filter, reset, logout; no full desk request');
  } finally {await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1});
