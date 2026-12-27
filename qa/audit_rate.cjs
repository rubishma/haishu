// Run after audit_cross.py in the same isolated instance.
const fs = require('fs'), path = require('path'), assert = require('assert/strict');
const {chromium} = require('playwright');
const [name, port] = process.argv.slice(2);
assert(/^qax[a-z0-9]+$/.test(name) && /^\d+$/.test(port));
const url = 'http://127.0.0.1:' + port;
const home = path.resolve(__dirname, '../runs', name);
(async () => {
  const browser = await chromium.launch({channel:'msedge', headless:true});
  try {
    const page = await browser.newPage({viewport:{width:1440, height:900}});
    const errors = [];
    page.setDefaultTimeout(12000);
    page.on('pageerror', e => errors.push(e.message));
    await page.route('**/*', r => new URL(r.request().url()).origin === url ? r.continue() : r.abort());
    assert.equal((await (await page.goto(url+'/health')).json()).instance, name);
    const click = name => page.getByRole('button', {name, exact:true}).first().click();
    await page.goto(url);
    await page.fill('[name=name]', 'clerk');
    await page.fill('[name=password]', JSON.parse(fs.readFileSync(path.join(home,'accounts.json'))).clerk);
    await click('登录工作台');
    await click('查看工单');
    const panel = page.locator('#assist-pane');
    await panel.locator('.assist-text').waitFor();
    const tables = page.locator('details').filter({has:page.locator('summary',{hasText:'展开适用价卡'})});
    await tables.locator('summary').click();
    const rows = await tables.locator('tbody tr').allInnerTexts();
    const cited = await panel.locator('[data-ref^="rates.csv:"]').evaluateAll(nodes => [...new Set(nodes.map(x=>x.dataset.ref))]);
    console.log('visible rates', rows, 'citations', cited);
    assert.equal(rows.length,1);
    assert.match(rows[0], /C1-1\/C1-2/);
    assert.deepEqual(cited,['rates.csv:2']);
    await panel.locator('[data-ref="rates.csv:2"]').first().click();
    await panel.locator('.assist-source').getByText('C1-1/C1-2',{exact:true}).waitFor();
    for (const width of [1440,390]) {
      await page.setViewportSize({width,height:900});
      await tables.evaluate(el=>el.scrollIntoView({block:'center'}));
      await page.screenshot({path:path.join(home, 'rate-'+width+'.png')});
      assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1));
    }
    await click('退出登录');
    await page.locator('[name=password]').waitFor();
    assert.deepEqual(errors,[]);
  } finally {
    await browser.close();
  }
})().catch(e=>{console.error(e.message);process.exitCode=1});
