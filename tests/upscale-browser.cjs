// Opt-in live browser smoke. Selects and uploads a benign fixture; never submits GPU work.
const { spawn } = require('node:child_process');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const assert = require('node:assert/strict');
const { CHROME, STUDIO_URL, VIDEO_FIXTURE, UPSCALE_RESULT } = process.env;
if (!CHROME || !STUDIO_URL || !VIDEO_FIXTURE) throw new Error('Set CHROME, STUDIO_URL and VIDEO_FIXTURE');
const profile = fs.mkdtempSync(path.join(os.tmpdir(), 'tela-browser-'));
const chrome = spawn(CHROME, ['--headless', '--no-sandbox', '--disable-gpu', '--no-proxy-server',
  '--disable-background-networking', '--remote-debugging-port=0', `--user-data-dir=${profile}`, 'about:blank'], {stdio:'ignore'});
const sleep = ms => new Promise(r => setTimeout(r,ms));
let sock;
const errors = [];
async function wait(fn) {
  for (let i=0;i<100;i++) { const value = await fn(); if (value) return value; await sleep(180); }
  throw new Error('Timed out waiting for UI');
}
(async () => {
  const port = await wait(() => { try { return fs.readFileSync(path.join(profile,'DevToolsActivePort'),'utf8').split('\n')[0]; } catch { return null; } });
  const page = (await (await fetch(`http://127.0.0.1:${port}/json/list`)).json()).find(tab => tab.type === 'page');
  sock = new WebSocket(page.webSocketDebuggerUrl);
  await new Promise((ok,fail) => { sock.onopen=ok; sock.onerror=fail; });
  let id = 0;
  const pending = new Map();
  sock.onmessage = ({data}) => {
    const msg = JSON.parse(data);
    if (msg.method === 'Runtime.exceptionThrown') errors.push(msg.params.exceptionDetails.exception?.description || msg.params.exceptionDetails.text);
    const p = pending.get(msg.id);
    if (p) { pending.delete(msg.id); msg.error ? p.reject(Error(msg.error.message)) : p.resolve(msg.result); }
  };
  function cmd(method, params={}) { return new Promise((resolve,reject) => { pending.set(++id,{resolve,reject}); sock.send(JSON.stringify({id,method,params})); }); }
  async function evalJs(expression) {
    const r = await cmd('Runtime.evaluate',{expression,returnByValue:true,awaitPromise:true});
    if (r.exceptionDetails) throw Error(r.exceptionDetails.exception?.description || r.exceptionDetails.text);
    return r.result.value;
  }
  const viewport = (width, height, mobile = false) => cmd('Emulation.setDeviceMetricsOverride', {width,height,deviceScaleFactor:1,mobile});
  const layout = () => evalJs(`(() => {
    const box = element => {
      const {left, top, right, bottom, width} = element.getBoundingClientRect();
      return {left, top, right, bottom, width};
    };
    return {controls:box(document.getElementById('upscaleControls') || document.getElementById('upscaleView').firstElementChild),
      stage:box(document.getElementById('upscaleStageHost'))};
  })()`);
  async function assertDesktopLayout(label) {
    const {controls,stage} = await layout();
    assert.ok(controls.width === 450 && stage.left > controls.right && Math.abs(stage.top-controls.top) < 1,
      `${label}: the stage must be to the right of the 450px parameter column (${JSON.stringify({controls,stage})})`);
  }
  await cmd('Runtime.enable');
  await viewport(1280, 900);
  await cmd('Page.navigate',{url:STUDIO_URL});
  await wait(() => evalJs(`typeof appStatus !== 'undefined' && !!appStatus?.version && galleryItems.some(x=>x.kind==='video')`));
  for (const tab of ['swap','image','video']) {
    await evalJs(`document.getElementById('tab-${tab}').click()`);
    assert.equal(await evalJs('task'),tab);
  }
  const chosen = await evalJs(`(() => { const it=galleryItems.find(x=>x.kind==='video'); document.querySelectorAll('.gal-card')[galleryItems.indexOf(it)].click(); document.getElementById('stVidUpscale').click(); return it.name; })()`);
  assert.equal(await evalJs(`task==='upscale' && upscaleForm.source.name===${JSON.stringify(chosen)}`),true);
  await wait(() => evalJs(`upscaleForm.available && upscaleForm.options.some(x=>x.source.kind==='swap')`));
  await assertDesktopLayout('Desktop');
  assert.equal(await evalJs(`document.getElementById('stVidEmpty').innerText.includes('超分成片')`),true);
  assert.deepEqual(await evalJs(`(() => {const preview=document.getElementById('upscaleSourcePreview');
    return {open:preview.open, playable:!!preview.querySelector('video').getAttribute('src')};})()`), {open:false,playable:true});
  await evalJs(`document.querySelector('#upscaleSourcePreview summary').click()`);
  assert.equal(await evalJs(`document.getElementById('upscaleSourcePreview').open`),true);
  await evalJs(`document.querySelector('#upscaleSourcePreview summary').click(); document.getElementById('btn-pro').click()`);
  await assertDesktopLayout('Professional mode');
  assert.equal(await evalJs(`mode==='pro' && task==='upscale' && upscaleForm.source.name===${JSON.stringify(chosen)} && document.querySelectorAll('#st-video').length===1 && document.querySelectorAll('#galRow').length===1`),true);
  await viewport(390, 844, true);
  const small = await layout();
  assert.ok(small.stage.top > small.controls.bottom && Math.abs(small.stage.left-small.controls.left) < 1 && small.stage.right <= 390,
    `Mobile: the stage must fit below the controls (${JSON.stringify(small)})`);
  const doc = await cmd('DOM.getDocument');
  const input = await cmd('DOM.querySelector',{nodeId:doc.root.nodeId,selector:'#upscaleFile'});
  await cmd('DOM.setFileInputFiles',{nodeId:input.nodeId,files:[path.resolve(VIDEO_FIXTURE)]});
  await wait(() => evalJs(`upscaleForm.source?.kind==='upload' && !document.getElementById('upscaleStart').disabled`));
  for (const [preset, expected] of [['1080p','1920×1080'],['2k','2560×1440'],['4k','3840×2160']]) {
    await evalJs(`document.getElementById('upscaleResolution').value=${JSON.stringify(preset)}; previewUpscale()`);
    assert.match(await evalJs(`document.getElementById('upscaleDimensions').textContent`), new RegExp(expected));
  }
  await viewport(1280, 900);
  await evalJs(`I18n.ready`);
  const sourceName = await evalJs(`document.getElementById('upscaleSourceName').textContent`);
  assert.equal(sourceName, path.basename(VIDEO_FIXTURE));
  const payload = await evalJs(`JSON.stringify(upscalePayload())`);
  await evalJs(`document.querySelector('[data-language="en"]').click()`);
  assert.equal(await evalJs(`document.getElementById('tab-upscale').textContent`), 'Upscale');
  assert.equal(await evalJs(`document.getElementById('upscaleStart').textContent`), 'Start Upscale');
  assert.equal(await evalJs(`document.getElementById('upscaleService').textContent`), 'ReCaVSR is connected');
  assert.equal(await evalJs(`document.querySelector('#upscaleSourcePreview summary').textContent`), 'Source Preview');
  assert.equal(await evalJs(`document.getElementById('upscaleSourceName').textContent`), sourceName);
  assert.equal(await evalJs(`JSON.stringify(upscalePayload())`), payload);
  await assertDesktopLayout('English desktop');
  await evalJs(`document.querySelector('[data-language="zh-CN"]').click()`);
  assert.equal(await evalJs(`document.getElementById('tab-upscale').textContent`), '视频超分');
  if (UPSCALE_RESULT) {
    const index = await evalJs(`galleryItems.findIndex(x=>x.name===${JSON.stringify(UPSCALE_RESULT)} && x.meta?.operation==='upscale')`);
    assert.ok(index >= 0 && index < 12, 'Result is visible in the recent gallery');
    await evalJs(`document.querySelectorAll('.gal-card')[${index}].click()`);
    assert.equal(await evalJs(`task==='video' && document.getElementById('stVidReuse').classList.contains('hidden')`),true);
    await wait(() => evalJs(`document.getElementById('vidMainOut').videoWidth===1920 && document.getElementById('vidMainOut').videoHeight===1080`));
    await evalJs(`(() => {const player=document.getElementById('vidMainOut'); player.muted=true; return player.play();})()`);
    await wait(() => evalJs(`document.getElementById('vidMainOut').currentTime > 0.25`));
    console.log('Real 1080P result played in 视频成片舞台 from 最近作品');
  }
  assert.deepEqual(errors, []);
  console.log('Browser two-column and narrow layouts, handoff, upload, resolution previews and Chinese/English switching passed');
})().catch(e => { console.error(e, errors); process.exitCode=1; }).finally(() => {
  sock?.close(); chrome.kill();
  chrome.once('exit', () => fs.rmSync(profile,{recursive:true,force:true}));
});
