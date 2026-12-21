// Run with an isolated test database and Chrome installed.
const { chromium } = require('playwright-core');
const { spawn } = require('node:child_process');
const { once } = require('node:events');
const assert = require('node:assert/strict');
const base = 'http://127.0.0.1:18761';
let server;

async function start() {
  server = spawn('python', ['-m','uvicorn','app.main:app','--no-access-log','--port','18761'],
    {stdio:'inherit',env:{...process.env, USE_MOCK_DATA:'true', LLM_PROVIDER:'openai', MCP_TRANSPORT:'stdio', OPENAI_API_KEY:'', LANGSMITH_TRACING:'false'}});
  for(let i=0; i<100; i++){
    await new Promise(resolve=>setTimeout(resolve,200));
    assert.equal(server.exitCode,null);
    if(await fetch(base+'/health').then(r=>r.ok).catch(()=>false)) return;
  }
  throw Error('Startup failed');
}
async function stop(){
  if(server && server.exitCode===null && server.kill('SIGTERM')) await once(server,'exit');
}
async function test(){
  await start();
  const browser = await chromium.launch({channel:'chrome'});
  try {
    const p = await browser.newPage({viewport:{width:360,height:780}});
    p.setDefaultTimeout(8000);
    p.on('pageerror',e=>console.error(e.message));
    p.on('console',msg=>{if(msg.type()==='error')console.error(msg.text().slice(0,160))});
    await p.goto(base);
    assert.equal(await p.title(),'ThinkAway · Multi-Agent AI Travel Planning Platform');
    assert.equal(await p.innerText('.wordmark'),'ThinkAway');
    assert.equal(await p.innerText('.tagline'),'Think smart. Get away.');
    assert.equal(await p.locator('.wordmark').evaluate(el=>getComputedStyle(el).color),'rgb(21, 62, 53)');
    assert.equal(await p.locator('.wordmark span').evaluate(el=>getComputedStyle(el).color),'rgb(217, 133, 72)');
    assert.equal(await p.locator('body').evaluate(el=>getComputedStyle(el).backgroundColor),'rgb(245, 243, 235)');
    async function submit(text){
      await p.fill('#query',text);
      await p.press('#query','Control+Enter');
      await p.waitForFunction(()=>!document.querySelector('#form button').disabled);
    }
    await submit('Write a Python sorting function');
    assert.match(await p.innerText('#notice'),/travel/);
    await submit('Plan a trip');
    assert.match(await p.innerText('#notice'),/Where/);
    await submit('Goa');
    await submit('Delhi');
    await p.waitForSelector('#draft');
    assert.equal(await p.locator('#budget tr').count(),6);
    await stop();
    await start();
    await p.reload();
    await p.waitForSelector('#draft');
    await p.fill('#feedback','more beaches, fewer temples <img src=x onerror=alert(1)>');
    await p.click('#revise');
    await p.getByText('REVISION 1').waitFor();
    assert.equal(await p.locator('article img').count(),0);
    await p.click('#approve');
    await p.waitForSelector('#result');
    assert(await p.evaluate(()=>document.documentElement.scrollWidth<=360));
    const download=p.waitForEvent('download');
    await p.click('#pdf');
    const pdf=await download;
    assert.match(pdf.suggestedFilename(),/^ThinkAway_Goa_\d{4}-\d\d-\d\d.pdf$/);
    const bytes=require('node:fs').readFileSync(await pdf.path());
    assert.equal(bytes.subarray(0,5).toString(),'%PDF-');
    assert(bytes.length>20000);
    assert(bytes.includes('/Title (ThinkAway travel plan)'));
    assert(bytes.includes('/Author (ThinkAway)'));
    assert.match(bytes.toString('latin1'),/MediaBox\s*\[0(?:\.0*)? 0(?:\.0*)? 595\.\d+ 841\.\d+/);
    console.log('PDF bytes',bytes.length);
    await p.click('#reset');
    await p.waitForSelector('#query');
    await p.click('[data-example^="Plan"]');
    await p.click('#form .primary');
    await p.waitForSelector('#draft');
    assert.equal(await p.locator('#draft .day').count(),4);
    await p.click('#approve');
    await p.waitForSelector('#result');
    const full=p.waitForEvent('download');
    await p.click('#pdf');
    assert((await (await full).path()));
    await p.click('#reset');
    await p.waitForSelector('#query');
    await p.route('**/api/plan',route=>route.abort(),{times:1});
    await submit('Weather in Manali next week');
    await p.click('#retry');
    await p.waitForSelector('#result');
    assert.match(await p.innerText('#result'),/Weather/);
    console.log('Browser flow passed');
  } finally {await browser.close()}
}
test().finally(stop).catch(e=>{console.error(e.message);process.exitCode=1});
