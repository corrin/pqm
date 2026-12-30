// The tab ID stays unique within a browser session. Extra tabs belong to the user.
async function release(api, owner) {
  const tabs = await api.tabs.query({windowId: owner.windowId});
  if (tabs.some(tab => tab.id === owner.tabId)) await api.tabs.remove(owner.tabId);
  await api.storage.session.remove(owner.key);
}

async function withWindow(api, key, url, inspect, timeout = 20000) {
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
    return await Promise.race([inspect(owner.tabId), limit]);
  } finally {
    clearTimeout(timer);
    await release(api, owner);
  }
}

// Executed in the Facebook home page. Never follow a conversation link.
async function inbox() {
  const wait = () => new Promise(resolve => setTimeout(resolve, 400));
  let opened = false;
  for (let i=0; i<32; i++) {
    if (location.origin !== 'https://www.facebook.com') return {state:'Redirect'};
    if (document.querySelector('input[type=password]') || location.pathname.startsWith('/login'))
      return {state:'SignIn'};
    if (location.pathname !== '/') return {state:'UnexpectedPage'};
    const panel = document.querySelector('[role="dialog"][aria-label*="Messenger" i], [role="dialog"][aria-label="Chats" i]');
    const root = panel || document;
    if (opened || panel) {
      if (root.querySelector('[aria-label="Enter PIN" i], [aria-label="Restore chat history" i], [aria-label="Sync now" i]'))
        return {state:'RestorePrompt'};
      const paths = new Set();
      for (const link of root.querySelectorAll('a[href*="/messages/"]')) {
        const u = new URL(link.href);
        if (u.origin === location.origin && /^\/messages\/(?:e2ee\/)?t\/[^/]+\/?$/.test(u.pathname))
          paths.add(u.pathname.replace(/\/$/,''));
      }
      if (paths.size) return {state:'ThreadLinksVisible', links:paths.size,
        encryptedLinks:[...paths].filter(p => p.includes('/e2ee/')).length};
    } else {
      const buttons = document.querySelectorAll('[role="navigation"] [role="button"][aria-label="Messenger"], [role="banner"] [role="button"][aria-label="Messenger"]');
      if (buttons.length === 1 && !buttons[0].closest('a')) {
        if (buttons[0].getAttribute('aria-expanded') !== 'true') buttons[0].click();
        opened = true;
      }
    }
    await wait();
  }
  return {state:opened ? 'InboxUnverified' : 'ControlUnavailable'};
}

async function probe(api) {
  const started = Date.now();
  const desktop = await api.idle.queryState(60);
  let result;
  try {
    result = await withWindow(api, 'facebook', 'https://www.facebook.com/', async tabId => {
      for (let i=0; i<24; i++) {
        const tab = await api.tabs.get(tabId);
        if (tab.status === 'complete' && tab.url?.startsWith('https://www.facebook.com/')) {
          const [frame] = await api.scripting.executeScript({target:{tabId}, func:inbox});
          return frame?.result || {state:'NoResult'};
        }
        await new Promise(resolve => setTimeout(resolve, 250));
      }
      return {state:'PageUnavailable'};
    });
  } catch (error) {
    result = {state:error.message === 'Timeout' ? 'Timeout' : 'WindowOrScriptFailed'};
  }
  const report = {started, desktop, ...result, finished:Date.now(), endDesktop:await api.idle.queryState(60)};
  await api.storage.local.set({[desktop]:report});
  await api.action.setTitle({title:'PQM Messenger · '+desktop+' · '+result.state});
  await api.action.setBadgeText({text:result.links ? String(result.links) : '!'});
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
