// The tab ID stays unique within a browser session. Extra tabs belong to the user.
async function release(api, owner) {
  const tabs = await api.tabs.query({windowId: owner.windowId});
  if (tabs.some(tab => tab.id === owner.tabId)) await api.tabs.remove(owner.tabId);
  await api.storage.session.remove(owner.key);
}

async function withWindow(api, key, url, inspect, {timeout = 20000, save} = {}) {
  const previous = (await api.storage.session.get(key))[key];
  if (previous) await release(api, previous);
  const win = await api.windows.create({url:'about:blank', focused:false, type:'popup'});
  const owner = {key, windowId:win.id, tabId:win.tabs[0].id};
  let timer;
  try {
    await api.storage.session.set({[key]:owner});
    await api.tabs.update(owner.tabId, {url});
    const limit = new Promise((_, reject) => {
      timer = setTimeout(() => reject(Error('Timeout')), timeout);
    });
    const result = await Promise.race([inspect(owner.tabId), limit]);
    if (save) await save(result);
    return result;
  } finally {
    clearTimeout(timer);
    await release(api, owner);
  }
}

// Executed in the Facebook home page. Never follow a conversation link.
async function inbox() {
  const wait = () => new Promise(resolve => setTimeout(resolve, 400));
  let opened = false, checkedAt = 0;
  let restore = false;
  const deadline = Date.now()+11000;
  while (Date.now() < deadline) {
    if (location.origin !== 'https://www.facebook.com') return {state:'Redirect'};
    if (document.querySelector('input[type=password]') || location.pathname.startsWith('/login'))
      return {state:'SignIn'};
    if (location.pathname !== '/') return {state:'UnexpectedPage'};
    const panel = document.querySelector('[role="dialog"][aria-label*="Messenger" i], [role="dialog"][aria-label="Chats" i]');
    const root = panel || document;
    if (opened || panel) {
      if (!checkedAt) checkedAt = Date.now();
      restore ||= Boolean(document.querySelector('input[aria-label*="PIN" i], input[placeholder*="PIN" i], [aria-label="Restore chat history" i], [aria-label="Sync now" i]')) ||
        [...document.querySelectorAll('button,[role="button"]')].some(n=>/^forgot (your )?pin\??$/i.test(n.textContent.trim()));
      const paths = new Set();
      for (const link of root.querySelectorAll('a[href*="/messages/"]')) {
        const u = new URL(link.href);
        if (u.origin === location.origin && /^\/messages\/(?:e2ee\/)?t\/[^/]+\/?$/.test(u.pathname))
          paths.add(u.pathname.replace(/\/$/,''));
      }
      if (paths.size && (restore || Date.now()-checkedAt>=3000)) return {state:restore ? 'RestorePrompt' : 'ThreadLinksVisible', links:paths.size,
        encryptedLinks:[...paths].filter(p => p.includes('/e2ee/')).length};
    } else {
      const buttons = [...new Set([...document.querySelectorAll('[aria-label="Messenger"][aria-haspopup="dialog"]')]
        .map(n=>n.closest('[role="button"],button'))
        .filter(n=>n && !n.closest('a,[aria-hidden="true"]') && n.checkVisibility({visibilityProperty:true,opacityProperty:true})))];
      if (buttons.length === 1) {
        if (buttons[0].getAttribute('aria-expanded') !== 'true') buttons[0].click();
        opened = true;
      }
    }
    await wait();
  }
  if (restore) return {state:'RestorePrompt'};
  if (opened) return {state:'InboxUnverified'};
  return {state:document.querySelector('[role="navigation"], [role="banner"]') ?
    'ControlUnavailable' : 'NavigationUnavailable'};
}

async function probe(api) {
  const started = Date.now();
  const desktop = await api.idle.queryState(60);
  async function save(result) {
    const report = {started, desktop, ...result, finished:Date.now(), endDesktop:await api.idle.queryState(60)};
    await api.storage.local.set({[desktop]:report});
    await api.action.setTitle({title:'PQM Messenger · '+desktop+' · '+result.state});
    await api.action.setBadgeText({text:result.state === 'ThreadLinksVisible' ? String(result.links) : '!'});
  }
  try {
    await withWindow(api, 'facebook', 'https://www.facebook.com/', async tabId => {
      for (let i=0; i<24; i++) {
        const tab = await api.tabs.get(tabId);
        if (tab.status === 'complete' && tab.url?.startsWith('https://www.facebook.com/')) {
          const [frame] = await api.scripting.executeScript({target:{tabId}, func:inbox});
          return frame?.result || {state:'NoResult'};
        }
        await new Promise(resolve => setTimeout(resolve, 250));
      }
      return {state:'PageUnavailable'};
    }, {save});
  } catch (error) {
    await save({state:error.message === 'Timeout' ? 'Timeout' : 'WindowOrScriptFailed'});
  }
}

if (typeof chrome === 'undefined') module.exports = {withWindow, inbox, probe};
else {
  let running;
  function start() {
    return running ??= probe(chrome).finally(() => {running = null;});
  }
  chrome.runtime.onInstalled.addListener(() => {
    chrome.alarms.create('locked-check', {delayInMinutes:2});
    start();
  });
  chrome.alarms.onAlarm.addListener(a => {if (a.name === 'locked-check') start();});
  chrome.action.onClicked.addListener(start);
}
