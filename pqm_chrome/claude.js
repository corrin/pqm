// The page functions run in the task tab in the signed-in Chrome session.
const claudeHost='nz.pqm.messenger';
const claudeExport='https://claude.ai/new#settings/data-privacy-controls/export-data';

async function claudePage(step,arg) {
  const pause=ms=>new Promise(resolve=>setTimeout(resolve,ms));
  // A date segment names itself and its field: aria-label="year, " aria-labelledby="segment field".
  const own=n=>n?.getAttribute('aria-label') || n?.textContent || '';
  const name=n=>((n.getAttribute('aria-labelledby')||'').split(/\s+/)
    .map(id=>own(document.getElementById(id))).join(' ').trim() || n.getAttribute('aria-label') ||
    [...(n.labels||[])].map(l=>l.textContent.trim()).join(' ') || n.textContent || '').replace(/\s+/g,' ').trim();
  const roles={button:'button',radio:'[role=radio],input[type=radio]',spin:'[role=spinbutton]',
    field:'input:not([type=radio]):not([type=checkbox])'};
  let missing='ControlUnavailable';
  const find=(role,label)=>{
    const hits=[...document.querySelectorAll(roles[role])].filter(n=>
      name(n)===label && !n.disabled && n.getAttribute('aria-disabled')!=='true');
    if (hits.length!==1) missing=((hits.length?'Ambiguous':'Missing')+label.replace(/[^A-Za-z]/g,'')).slice(0,40);
    return hits.length===1 ? hits[0] : null;
  };
  const wait=async (fn,ms=25000)=>{
    missing='ControlUnavailable';
    for (const end=Date.now()+ms; Date.now()<end; await pause(300)) {
      if (location.origin!=='https://claude.ai') throw Error('ClaudeWrongPage');
      if (location.pathname.startsWith('/login')) throw Error('ClaudeSignInRequired');
      const value=fn();
      if (value) return value;
    }
    throw Error('Claude'+missing);
  };
  const bounds=[['From',arg?.from],['To',arg?.to]];
  const units=['year','month','day'];
  const shown=n=>Number(n?.getAttribute('aria-valuenow'));
  try {
    if (step==='range') {
      (await wait(()=>find('radio','Custom'))).click();
      for (const [bound,date] of bounds) for (const [i,unit] of units.entries()) {
        const target=Number(date.split('-')[i]), label=unit+', '+bound;
        await wait(()=>find('spin',label));
        for (let tries=0; shown(find('spin',label))!==target; tries++) {
          if (tries>40) throw Error('ClaudeDateMismatch');
          const field=await wait(()=>find('spin',label)), before=shown(field);
          // Day and month wrap around, so 2 reaches 31 in two presses.
          const span=Number(field.getAttribute('aria-valuemax')) || 31;
          const ahead=(target-before+span)%span;
          const up=unit==='year' ? before<target : ahead<=span/2;
          field.focus();
          field.dispatchEvent(new KeyboardEvent('keydown',{key:up?'ArrowUp':'ArrowDown',
            bubbles:true,cancelable:true}));
          // A busy page can miss a press. The next pass reads the value again.
          for (const end=Date.now()+3000; Date.now()<end && shown(find('spin',label))===before;) await pause(100);
        }
      }
      for (const [bound,date] of bounds) for (const [i,unit] of units.entries())
        if (shown(find('spin',unit+', '+bound))!==Number(date.split('-')[i])) throw Error('ClaudeDateMismatch');
      await wait(()=>find('button','Export'));
    } else if (step==='export') {
      (await wait(()=>find('button','Export'))).click();
      // Claude asks for an emailed code on some exports only.
      let send;
      try { send=await wait(()=>find('button','Send code'),15000); }
      catch (e) { if (e.message!=='ClaudeMissingSendcode') throw e; }
      send?.click();
      return {ok:true,code:Boolean(send)};
    } else if (step==='code') {
      const field=await wait(()=>find('field','Confirmation code'));
      field.focus();
      Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,'value').set.call(field,arg.code);
      field.dispatchEvent(new Event('input',{bubbles:true}));
      (await wait(()=>find('button','Continue'))).click();
      await wait(()=>!find('field','Confirmation code'));
    } else throw Error('ClaudeProtocol');
    return {ok:true};
  } catch (e) {
    const dialog=[...document.querySelectorAll('[role=dialog]')].at(-1);
    const controls=Object.keys(roles).filter(r=>r!=='button')
      .flatMap(r=>[...document.querySelectorAll(roles[r])].map(n=>r+' '+name(n)));
    return {error:/^Claude[A-Za-z]{1,40}$/.test(e.message)?e.message:'ClaudePageFailed',
      detail:[location.hash,...controls,dialog?.innerText||''].join(' | ').slice(0,1500)};
  }
}

// A link that starts no download leaves the server's answer in the tab.
async function claudeRefusal(api,tabId) {
  const [frame]=await api.scripting.executeScript({target:{tabId},func:()=>({
    status:performance.getEntriesByType('navigation')[0]?.responseStatus,
    where:location.pathname.split('/')[1],text:(document.body?.innerText||'').slice(0,300)})});
  const {status,where,text}=frame?.result||{};
  const e=Error(/already used/i.test(text) ? 'ClaudeLinkUsed' :
    status ? 'ClaudeDownloadHttp'+status : 'ClaudeDownloadUnavailable');
  e.detail=where+': '+text;
  return e;
}

// The link's page starts the download without a click. Chrome allows one such
// download per tab and silently drops the next, which still uses up its link.
async function claudeDownload(api,withWindow,link,{timeout=120000,start=20000}={}) {
  let id, started, finish;
  const begun=new Promise(resolve=>{started=resolve;});
  const ended=new Promise(resolve=>{finish=resolve;});
  const created=item=>{ if (id===undefined && item.url===link) { id=item.id; started(); } };
  const changed=delta=>{
    if (delta.id===id && ['complete','interrupted'].includes(delta.state?.current)) finish(delta.state.current);
  };
  api.downloads.onCreated.addListener(created);
  api.downloads.onChanged.addListener(changed);
  try {
    return await withWindow(api,'claude-download',link,async tabId=>{
      await Promise.race([begun,new Promise(resolve=>setTimeout(resolve,start))]);
      if (id===undefined)
        throw await claudeRefusal(api,tabId).catch(()=>Error('ClaudeDownloadUnavailable'));
      if (await ended==='interrupted') throw Error('ClaudeDownloadInterrupted');
      const [item]=await api.downloads.search({id});
      return {ok:true,path:item.filename};
    },{timeout});
  } finally {
    api.downloads.onCreated.removeListener(created);
    api.downloads.onChanged.removeListener(changed);
  }
}

// Python decides what is due, reads the mail and checks the archive. An open
// native port keeps this service worker alive while it waits.
async function claude(api,withWindow) {
  const port=api.runtime.connectNative(claudeHost);
  const inbox=[];
  let wake, closed=false;
  port.onMessage.addListener(m=>{inbox.push(m);wake?.();});
  port.onDisconnect.addListener(()=>{void api.runtime.lastError;closed=true;wake?.();});
  const next=async ()=>{
    while (!inbox.length && !closed) await new Promise(resolve=>{wake=resolve;});
    return inbox.shift() || {step:'done'};
  };
  try {
    port.postMessage({kind:'claude',desktop:await api.idle.queryState(60)});
    let job=await next();
    if (job.step==='done') return;
    await withWindow(api,'claude',claudeExport,async tabId=>{
      for (; job.step!=='done'; job=await next()) {
        let reply;
        try {
          if (job.step==='download') reply=await claudeDownload(api,withWindow,job.link);
          else {
            for (let i=0; (await api.tabs.get(tabId)).status!=='complete' && i<100; i++)
              await new Promise(resolve=>setTimeout(resolve,300));
            const [frame]=await api.scripting.executeScript({target:{tabId},func:claudePage,args:[job.step,job]});
            reply=frame?.result || {error:'ClaudePageFailed'};
          }
        } catch (e) {
          reply={error:/^Claude[A-Za-z0-9]{1,40}$/.test(e.message)?e.message:'ClaudeBrowserFailed',detail:e.detail};
        }
        port.postMessage(reply);
      }
    },{timeout:840000});
  } finally {port.disconnect();}
}

if (typeof module!=='undefined') module.exports={claude,claudePage,claudeDownload};
