/* Account history stays in Chrome. The native host receives visible turns only. */
const base = 'https://chatgpt.com';
const host = 'nz.pqm.chatgpt';
const pause = ms => new Promise(resolve => setTimeout(resolve, ms));
const valid = id => typeof id === 'string' && /^[a-zA-Z0-9_-]{1,128}$/.test(id);

async function request(path, access) {
  const headers = {Accept: 'application/json'};
  if (access) headers.Authorization = 'Bearer ' + access;
  const response = await fetch(base + path, {credentials:'include', headers,
    redirect:'error', cache:'no-store', signal:AbortSignal.timeout(25000)});
  if (!response.ok) throw Error('HTTP' + response.status);
  return response.json();
}

async function inventory(get,progress=async()=>{},since=0) {
  const chats = new Map();
  function add(item, project) {
    if (!valid(item.id) || !Number.isFinite(Date.parse(item.update_time))) throw Error('InvalidIndex');
    const prev = chats.get(item.id);
    chats.set(item.id,{id:item.id,updated:Math.max(prev?.updated || 0,Date.parse(item.update_time)),
      project:project || prev?.project || null});
  }
  for (const archived of [false,true]) {
    const seen = new Set();
    for (let offset=0; ; ) {
      const page = await get('/backend-api/conversations?order=updated&limit=100&hide_snorlax=false&is_archived='+archived+'&offset='+offset);
      if (!Array.isArray(page.items)) throw Error('InvalidIndex');
      const before = seen.size;
      for (const item of page.items) { add(item); seen.add(item.id); }
      await progress(archived?'archives':'active',chats.size);
      offset += page.items.length;
      if (page.items.length && before===seen.size) throw Error('RepeatedPage');
      // Active and archived lists are newest-updated first. A pinned chat
      // can be older than the collection window even on the first page.
      if (page.items.length && page.items.every(item=>Date.parse(item.update_time)<since)) break;
      if (Number.isInteger(page.total) ? offset>=page.total : page.items.length<100) break;
      if (!page.items.length) throw Error('IncompleteIndex');
    }
  }
  async function pages(path, cursor, accept) {
    const seen = new Set();
    do {
      if (seen.has(String(cursor))) throw Error('RepeatedCursor');
      seen.add(String(cursor));
      const page = await get(path+(cursor==null?'':(path.includes('?')?'&':'?')+'cursor='+encodeURIComponent(cursor)));
      if (!Array.isArray(page.items)) throw Error('InvalidProjectIndex');
      for (const item of page.items) await accept(item);
      await progress('projects',chats.size);
      cursor = page.cursor ?? page.next_cursor;
      if (!page.items.length && cursor) throw Error('IncompleteProjectIndex');
    } while (cursor);
  }
  await pages('/backend-api/gizmos/snorlax/sidebar?conversations_per_gizmo=0',null,async item=>{
    const id = item.gizmo?.gizmo?.id;
    if (!valid(id)) throw Error('InvalidProject');
    await pages('/backend-api/gizmos/'+id+'/conversations','0',c=>add(c,id));
  });
  return Array.from(chats.values());
}

function selected(chat,id) {
  if ((chat.conversation_id || chat.id)!==id || !chat.current_node) throw Error('InvalidChat');
  let key=chat.current_node;
  const seen=new Set(), messages=[];
  while (key !== null) {
    const node=chat.mapping?.[key];
    if (!node || seen.has(key)) throw Error('InvalidBranch');
    seen.add(key);
    const m=node.message;
    if (m && ['user','assistant'].includes(m.author?.role) &&
        !m.metadata?.is_visually_hidden_from_conversation && (!m.recipient || m.recipient==='all')) {
      const text=(m.content?.parts || []).filter(x=>typeof x==='string').join('\n');
      messages.push({id:m.id,role:m.author.role,at:m.create_time,text,
        automated:!!(m.metadata?.is_automated || m.metadata?.task_id)});
    }
    key=node.parent;
  }
  return {id,title:chat.title,project:chat.gizmo_id || null,messages:messages.reverse()};
}

let running;
async function sync() {
  const port=chrome.runtime.connectNative(host);
  let rejectPending;
  port.onDisconnect.addListener(()=>{void chrome.runtime.lastError;rejectPending?.(Error('HostDisconnected'));});
  const send = data => new Promise((resolve,reject)=>{
    rejectPending=reject;
    function done(result) {
      port.onMessage.removeListener(done);
      rejectPending=null;
      if (!result.ok) reject(Error(result.reason)); else resolve(result);
    }
    port.onMessage.addListener(done);
    port.postMessage(data);
  });
  try {
    const session=await request('/api/auth/session');
    if (!session.accessToken || !session.user?.id) throw Error('SignIn');
    const get = path=>request(path,session.accessToken);
    const {since}=await send({kind:'window',user:session.user.id});
    const chats=await inventory(get,(stage,count)=>send({kind:'progress',stage,count}),since);
    const {todo}=await send({kind:'start',user:session.user.id,chats});
    for (const id of todo) {
      if (!valid(id)) throw Error('InvalidID');
      await pause(1600);
      const chat=selected(await get('/backend-api/conversation/'+id),id);
      await send({kind:'chat',chat});
    }
    await send({kind:'finish'});
    await chrome.action.setBadgeText({text:''});
  } catch(e) {
    const reason=/^[A-Za-z0-9]{1,42}$/.test(e.message)?e.message:e.name;
    try { await send({kind:'error',reason,stack:e.stack}); } catch {}
    await chrome.action.setBadgeText({text:'!'});
  } finally {port.disconnect();}
}
function start() {
  if (!running) running=sync().finally(()=>{running=null;});
  return running;
}
if (typeof chrome !== 'undefined') {
  const schedule=()=>chrome.alarms.create('pqm',{periodInMinutes:60});
  chrome.runtime.onInstalled.addListener(()=>{schedule();start();});
  chrome.runtime.onStartup.addListener(()=>{schedule();start();});
  chrome.alarms.onAlarm.addListener(a=>{if(a.name==='pqm') start();});
  chrome.action.onClicked.addListener(start);
} else {
  module.exports={inventory,selected};
}
