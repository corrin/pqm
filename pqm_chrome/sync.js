// These functions run in the task tab in the signed-in Chrome session.
async function snapshotIndex() {
  if (location.origin!=='https://www.messenger.com' || location.pathname!=='/')
    return {error:'WrongPage'};
  const wait = ms=>new Promise(resolve=>setTimeout(resolve,ms));
  for (let i=0;i<20;i++) {
    if (document.querySelector('input[aria-label*="PIN" i],input[placeholder*="PIN" i]'))
      return {error:'RestorePrompt'};
    if (document.querySelector('a[href*="/t/"]')) break;
    if (document.querySelector('input[type=password]')) return {error:'SignIn'};
    await wait(500);
  }
  await wait(2500);
  const links = new Set([...document.querySelectorAll('a[href*="/t/"]')].map(a=>a.pathname));
  if (!links.size) return {error:'InboxUnavailable'};
  let db;
  try {
    const names=(await indexedDB.databases()).map(d=>d.name).filter(n=>/^reverb_v1_\d+$/.test(n));
    if (names.length!==1) return {error:'IndexUnavailable'};
    db=await new Promise((resolve,reject)=>{
      const r=indexedDB.open(names[0]);
      r.onupgradeneeded=()=>r.transaction.abort();
      r.onsuccess=()=>resolve(r.result);
      r.onerror=()=>reject(r.error);
    });
    const groups=new Map();
    await new Promise((resolve,reject)=>{
      const tx=db.transaction('message','readonly');
      tx.onabort=()=>reject(tx.error);
      tx.oncomplete=resolve;
      const cursor=tx.objectStore('message').openCursor();
      cursor.onsuccess=()=>{
        const item=cursor.result;
        if (!item) return;
        const {threadId,messageId,timestampMs}=item.value;
        if (!(threadId instanceof ArrayBuffer) || !threadId.byteLength ||
            typeof messageId!=='string' || !Number.isSafeInteger(timestampMs)) {
          tx.abort();
          return;
        }
        // Only equality within this snapshot matters. The opaque thread ID stays in Chrome.
        const group=new Uint8Array(threadId).join('.');
        if (!groups.has(group)) groups.set(group,[]);
        groups.get(group).push([messageId,timestampMs]);
        item.continue();
      };
    });
    return {account:names[0].split('_').pop(),groups:[...groups.values()],links:links.size};
  } catch {
    return {error:'IndexUnavailable'};
  } finally {db?.close();}
}

function inboxChats() {
  const chats=new Map();
  for (const a of document.querySelectorAll('a[href*="/t/"]')) {
    if (!/^\/(?:e2ee\/)?t\/\d+\/?$/.test(a.pathname) || a.closest('[aria-hidden=true]') || !a.checkVisibility()) continue;
    chats.set(a.pathname.replace(/\/$/,''),a.innerText.split('\n').map(t=>t.trim()).filter(Boolean));
  }
  return [...chats].map(([path,lines])=>({path,lines}));
}

// The target is an enrolled name, or the path of a chat listed by inboxChats.
async function openChat(target) {
  if (location.origin!=='https://www.messenger.com' || location.pathname!=='/') return {state:'WrongPage'};
  const named=a=>target.startsWith('/') ? a.pathname.replace(/\/$/,'')===target :
    a.innerText.split('\n').some(line=>line.trim()===target);
  const candidates=[...document.querySelectorAll('a[href*="/t/"]')].filter(a=>
    a.origin===location.origin && /^\/(?:e2ee\/)?t\/\d+\/?$/.test(a.pathname) &&
    !a.closest('[aria-hidden=true]') && a.checkVisibility({visibilityProperty:true,opacityProperty:true}) &&
    named(a));
  if (new Set(candidates.map(n=>n.pathname)).size!==1) return {state:'UnknownPeer'};
  const link=candidates[0];
  const row=link.closest('[role=row]') || link;
  const labels=[row.innerText,...[...row.querySelectorAll('[aria-label],[alt]')].map(n=>n.ariaLabel||n.alt)];
  let unread=labels.some(t=>/\bunread\b/i.test(t));
  if (!unread && !(labels.some(t=>/^Seen\b/i.test(t)) && /(^|\n)You:/.test(link.innerText))) {
    const menu=row.querySelector('[role=button][aria-haspopup=menu][aria-label*="option" i]');
    if (menu && !link.contains(menu)) {
      menu.click();
      await new Promise(resolve=>setTimeout(resolve,650));
      unread=[...document.querySelectorAll('[role=menuitem]')]
        .some(n=>n.innerText.trim().toLowerCase()==='mark as read');
      menu.click();
    }
  }
  if (!link.isConnected || !named(link)) return {state:'ListChanged'};
  const path=link.pathname.replace(/\/$/,'');
  link.click();
  return {state:'Opened',path,unread};
}

// Runs on the inbox page. With the chat still open, Messenger would mark it read again.
async function markUnread(path) {
  if (location.origin!=='https://www.messenger.com' || location.pathname!=='/') return {state:'WrongPage'};
  const link=[...document.querySelectorAll('a[href*="/t/"]')].find(a=>
    a.pathname.replace(/\/$/,'')===path && !a.closest('[aria-hidden=true]') && a.checkVisibility());
  const menu=link?.closest('[role=row]')?.querySelector('[role=button][aria-haspopup=menu][aria-label*="option" i]');
  if (!menu || link.contains(menu)) return {state:'MenuUnavailable'};
  const item=async name=>{
    menu.click();
    await new Promise(resolve=>setTimeout(resolve,650));
    return [...document.querySelectorAll('[role=menuitem]')].find(n=>n.innerText.trim().toLowerCase()===name);
  };
  const action=await item('mark as unread');
  if (action) action.click();
  else menu.click();
  await new Promise(resolve=>setTimeout(resolve,650));
  const marked=Boolean(await item('mark as read'));
  menu.click();
  return {state:marked?'MarkedUnread':'StillRead'};
}

function renderedThread(path) {
  if (location.origin!=='https://www.messenger.com' || location.pathname.replace(/\/$/,'')!==path)
    return {state:'WrongPage'};
  const messages=[];
  for (const n of document.querySelectorAll('[aria-label]')) {
    const label=n.getAttribute('aria-label');
    const match=label.match(/\bmessage sent\b([^\n]*?)\b(\d{1,2}:\d{2})\s+by\s+([^:\n]+):\s+([\s\S]+)/i);
    if (!match || n.closest('[aria-hidden=true]') || !n.checkVisibility({visibilityProperty:true})) continue;
    const [,day,clock,author,text]=match;
    messages.push({day:day.trim(),clock:clock.padStart(5,'0'),author:author.trim(),text:text.trim()});
  }
  return {state:'Captured',messages};
}

if (typeof module!=='undefined') module.exports={snapshotIndex,inboxChats,openChat,markUnread,renderedThread};
