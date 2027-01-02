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

const host='nz.pqm.messenger';
const home='https://www.messenger.com/';
const pause=ms=>new Promise(resolve=>setTimeout(resolve,ms));

async function capture(api,tabId,func,...args) {
  const [frame]=await api.scripting.executeScript({target:{tabId},func,args});
  if (frame?.result===undefined) throw Error('BrowserFailure');
  return frame.result;
}

async function ready(api,tabId) {
  for (let i=0;i<40;i++) {
    const tab=await api.tabs.get(tabId);
    if (tab.status==='complete' && tab.url?.startsWith(home)) return;
    await pause(300);
  }
  throw Error('InboxUnavailable');
}

async function collect(api,tabId,signal,audit=false) {
  const run=(func,...args)=>{
    signal.throwIfAborted();
    return capture(api,tabId,func,...args);
  };
  await ready(api,tabId);
  const snapshot=await run(snapshotIndex);
  if (snapshot.error) throw Error(snapshot.error);
  const plan=await api.runtime.sendNativeMessage(host,{kind:'plan',snapshot,audit});
  if (plan.failed) return plan;
  const captures={};
  let leftRead=0, atHome=true;
  const goHome=async ()=>{
    signal.throwIfAborted();
    if (atHome) return;
    await api.tabs.update(tabId,{url:home});
    await ready(api,tabId);
    await pause(3000);
    atHome=true;
  };
  async function read(target,need) {
    await goHome();
    const selected=await run(openChat,target);
    atHome=false;
    if (selected.state!=='Opened') return selected;
    try {
      await pause(3500);
      const thread=await run(renderedThread,selected.path);
      for (let i=0;i<4 && thread.state==='Captured' && thread.messages.length<need;i++) {
        const status=await run(earlierMessages);
        if (status.state==='ConversationChanged') break;
        await pause(750);
        const page=await run(renderedThread,selected.path);
        if (page.state!=='Captured' || !thread.messages.length) break;
        const key=JSON.stringify(thread.messages[0]);
        const pos=page.messages.findIndex(msg=>JSON.stringify(msg)===key);
        if (pos<=0 || page.messages.filter(msg=>JSON.stringify(msg)===key).length!==1) break;
        thread.messages.unshift(...page.messages.slice(0,pos));
      }
      return thread;
    } finally {
      if (selected.unread) {
        await goHome();
        if ((await run(markUnread,selected.path)).state!=='MarkedUnread') leftRead++;
      }
    }
  }
  for (const job of plan.jobs) captures[job.chat]=await read(job.peer,job.need);
  const found=[];
  if (plan.unknown) {
    await goHome();
    for (const chat of (await run(inboxChats)).filter(c=>!plan.peers.some(p=>c.lines.includes(p))).slice(0,12))
      found.push({...chat,...await read(chat.path,plan.unknown)});
  }
  signal.throwIfAborted();
  return api.runtime.sendNativeMessage(host,{kind:'finish',snapshot,captures,found,audit,leftRead});
}

async function sync(api) {
  const started=Date.now(), desktop=await api.idle.queryState(60);
  const controller=new AbortController();
  async function save(result) {
    const state=result.error || (result.recent ? 'Synced' : 'NoRecentIndexedMessages');
    const report={started,desktop,...result,state,finished:Date.now(),endDesktop:await api.idle.queryState(60)};
    await api.storage.local.set({[desktop]:report});
    await api.action.setTitle({title:'PQM Messenger · '+state});
    await api.action.setBadgeText({text:result.error?'!':''});
  }
  try {
    await withWindow(api,'messenger',home,id=>collect(api,id,controller.signal),{timeout:300000,save});
  } catch (e) {
    controller.abort();
    const reason=/^[A-Za-z]{1,40}$/.test(e.message)?e.message:'BrowserFailure';
    const failure=await api.runtime.sendNativeMessage(host,{kind:'failure',reason})
      .catch(()=>({error:'NativeHostUnavailable'}));
    await save(failure);
  }
}

if (typeof chrome==='undefined') module.exports={withWindow,sync};
else {
  importScripts('sync.js','content.js','claude.js');
  let running;
  const start=()=>running ??= sync(chrome).finally(()=>{running=null;});
  async function schedule() {
    if (!await chrome.alarms.get('messenger')) await chrome.alarms.create('messenger',{periodInMinutes:60});
    if (!await chrome.alarms.get('claude')) await chrome.alarms.create('claude',{periodInMinutes:5});
    await start();
  }
  let exporting;
  const exportDay=()=>exporting ??= claude(chrome,withWindow).catch(()=>{}).finally(()=>{exporting=null;});
  chrome.runtime.onInstalled.addListener(schedule);
  chrome.runtime.onStartup.addListener(schedule);
  chrome.alarms.onAlarm.addListener(a=>{if(a.name==='messenger') start(); if(a.name==='claude') exportDay();});
  chrome.action.onClicked.addListener(start);
  chrome.runtime.onMessage.addListener((message,sender,respond)=>{
    if (!['replay','incoming'].includes(message) || sender.url!==chrome.runtime.getURL('report.html')) return;
    if (running) {
      respond({error:'Busy'});
      return;
    }
    const controller=new AbortController();
    running=withWindow(chrome,'messenger',home,id=>collect(chrome,id,controller.signal,message),
      {timeout:60000}).then(respond,()=>respond({error:'CheckFailed'}))
      .finally(()=>{controller.abort(); running=null;});
    return true;
  });
}
