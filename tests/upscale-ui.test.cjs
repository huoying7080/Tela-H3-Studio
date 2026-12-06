const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const html = fs.readFileSync(path.join(__dirname, '../studio/static/index.html'), 'utf8');
const js = html.split('<script>').at(-1).split('</script>')[0];
function harness() {
  const calls = [], els = new Map();
  const document = { getElementById(id) {
    if (!els.has(id)) els.set(id, { value: id === 'upscaleResolution' ? '1080p' : '', classList: { toggle(){}, add(){}, remove(){} } });
    return els.get(id);
  } };
  const ctx = vm.createContext({document, window:{addEventListener(){}}, I18n:{protect:value => value}, URLSearchParams, setTimeout, clearTimeout, console});
  vm.runInContext(js, ctx);
  ctx.calls = calls;
  vm.runInContext(`setTask = t => calls.push(['tab',t]); apiJson = (path,opts) => {calls.push([path,opts]); return Promise.resolve({width:640,height:360,target_width:1920,target_height:1080});};`, ctx);
  return {ctx,calls};
}
test('tab, send button and resolution presets are in the requested order', () => {
  assert.match(html, /id="tab-image"[^>]*>超清生图<\/button>\s*<button[^>]*id="tab-upscale"[^>]*>视频超分/);
  assert.match(html, /id="stVidUpscale"[^>]*>送去视频超分<\/button>\s*<a[^>]*id="stVidDl"/);
  assert.match(html, /id="upscaleResolution"[^>]*>[\s\S]*?value="1080p"[\s\S]*?value="2k"[\s\S]*?value="4k"/);
});
test('handoff switches tab and selects exact file, but never submits', () => {
  const {ctx,calls} = harness();
  vm.runInContext(`activeStageItem = {kind:'video',name:'take.mp4',url:'/outputs/videos/take.mp4'}; handoffUpscale();`, ctx);
  assert.deepEqual(Array.from(calls[0]), ['tab', 'upscale']);
  assert.equal(vm.runInContext('upscaleForm.source.name',ctx), 'take.mp4');
  assert.equal(vm.runInContext('upscaleForm.source.kind',ctx), 'video');
  assert.ok(calls.every(entry => entry[0] !== '/api/upscale'));
});
