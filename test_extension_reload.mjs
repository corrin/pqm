// Runs the extension in Playwright's Chromium with networking blocked. Usage: node --test test_extension_reload.mjs
import assert from 'node:assert/strict';
import {spawn} from 'node:child_process';
import {once} from 'node:events';
import {appendFileSync, cpSync, globSync, mkdtempSync, readFileSync, rmSync, writeFileSync} from 'node:fs';
import {homedir, tmpdir} from 'node:os';
import {join} from 'node:path';
import test from 'node:test';

const caches = ['AppData/Local/ms-playwright', 'Library/Caches/ms-playwright', '.cache/ms-playwright'];
const builds = caches.flatMap(dir => globSync([
  'chromium-*/chrome-win*/chrome.exe', 'chromium-*/chrome-linux*/chrome',
  'chromium-*/chrome-mac*/*.app/Contents/MacOS/*'
], {cwd:join(homedir(), dir)}).map(file => join(homedir(), dir, file)));
const browser = process.env.CHROMIUM || builds.sort().at(-1);
const pause = ms => new Promise(resolve => setTimeout(resolve, ms));

async function start(extension, profile) {
  const chrome = spawn(browser, ['--headless=new', '--remote-debugging-port=0', '--user-data-dir=' + profile,
    '--no-first-run', '--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1',
    '--disable-features=DisableLoadExtensionCommandLineSwitch', '--load-extension=' + extension, 'about:blank'],
    {stdio:['ignore', 'ignore', 'pipe']});
  let log = '';
  chrome.stderr.on('data', data => { log += data; });
  let url;
  for (let i = 0; !url && i < 60; i++, await pause(250)) url = log.match(/ws:\/\/127\.0\.0\.1:\d+\/\S+/)?.[0];
  assert.ok(url, 'Browser did not start');
  const socket = new WebSocket(url);
  await once(socket, 'open');
  let id = 0;
  const waiting = new Map();
  socket.addEventListener('message', event => {
    const reply = JSON.parse(event.data);
    waiting.get(reply.id)?.(reply);
  });
  const send = (method, params = {}, sessionId) => Promise.race([pause(3000).then(() => ({})),
    new Promise(resolve => {
      waiting.set(++id, resolve);
      socket.send(JSON.stringify({id, method, params, sessionId}));
    })]);
  async function worker(expression, wanted) {
    let value;
    for (let i = 0; i < 40; i++, await pause(250)) {
      const targets = (await send('Target.getTargets')).result?.targetInfos || [];
      const target = targets.find(t => t.type === 'service_worker' && t.url.endsWith('/worker.js'));
      if (!target) continue;
      const {result} = await send('Target.attachToTarget', {targetId:target.targetId, flatten:true});
      if (!result) continue;
      value = (await send('Runtime.evaluate', {expression, returnByValue:true}, result.sessionId)).result?.result?.value;
      await send('Target.detachFromTarget', {sessionId:result.sessionId});
      if (value === wanted) return value;
    }
    return value ?? 'no worker';
  }
  async function stop() {
    const closed = once(chrome, 'exit');
    send('Browser.close');
    await closed;
  }
  return {send, worker, stop};
}

test('the reload page runs deployed code that a browser restart leaves cached', {timeout:90000}, async () => {
  const root = mkdtempSync(join(tmpdir(), 'pqm-reload-'));
  const extension = join(root, 'pqm_chrome'), profile = join(root, 'profile');
  const manifest = join(extension, 'manifest.json');
  cpSync('pqm_chrome', extension, {recursive:true});
  let chrome;
  try {
    const marker = "typeof deployed==='undefined' ? 'old' : 'new'";
    chrome = await start(extension, profile);
    assert.equal(await chrome.worker(marker, 'old'), 'old');
    const origin = await chrome.worker("location.origin", undefined);
    await pause(1500);
    await chrome.stop();

    writeFileSync(manifest, JSON.stringify({...JSON.parse(readFileSync(manifest, 'utf8')), version:'99.0.0'}));
    appendFileSync(join(extension, 'worker.js'), '\nvar deployed=true;\n');
    chrome = await start(extension, profile);
    console.log('after a browser restart:', await chrome.worker(marker, 'new'));

    appendFileSync(join(extension, 'worker.js'), '\nvar again=true;\n');
    writeFileSync(manifest, JSON.stringify({...JSON.parse(readFileSync(manifest, 'utf8')), version:'99.0.1'}));
    await chrome.send('Target.createTarget', {url:origin + '/reload.html'});
    assert.equal(await chrome.worker("typeof again==='undefined' ? 'old' : 'new'", 'new'), 'new');
  } finally {
    await chrome?.stop();
    rmSync(root, {recursive:true, force:true, maxRetries:10, retryDelay:200});
  }
});
