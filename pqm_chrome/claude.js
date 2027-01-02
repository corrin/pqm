// Reads changed Claude chats from the signed-in account. Chat text goes only to PQM's native host.
const claudeBase='https://claude.ai';
const claudeHost='nz.pqm.messenger';
const claudeId=id=>typeof id==='string' && /^[a-zA-Z0-9_-]{1,128}$/.test(id);

async function claudeRequest(path) {
  const response=await fetch(claudeBase+path,{credentials:'include',redirect:'error',cache:'no-store',
    headers:{Accept:'application/json'},signal:AbortSignal.timeout(60000)});
  if (response.ok) return response.json();
  // A signed-out session gets a JSON refusal. An HTML refusal is Claude's browser check.
  const json=response.headers.get('content-type')?.includes('json');
  throw Error([401,403].includes(response.status) && json ? 'SignIn' : 'HTTP'+response.status);
}

// Newest-updated chats come first, so a page older than the window ends the list.
async function claudeInventory(get,since) {
  const chats=new Map();
  const add=(org,item,project)=>{
    const updated=Date.parse(item.updated_at);
    if (!claudeId(item.uuid) || !Number.isFinite(updated)) throw Error('InvalidIndex');
    chats.set(item.uuid,{org,id:item.uuid,updated,
      project:item.project_uuid || project || chats.get(item.uuid)?.project || null});
    return updated;
  };
  const orgs=await get('/api/organizations');
  if (!Array.isArray(orgs)) throw Error('InvalidIndex');
  for (const {uuid:org} of orgs.filter(o=>o.capabilities?.includes('chat'))) {
    if (!claudeId(org)) throw Error('InvalidIndex');
    const base='/api/organizations/'+org;
    for (let offset=0;;) {
      const page=await get(base+'/chat_conversations_v2?limit=100&consistency=strong&offset='+offset);
      if (!Array.isArray(page.data)) throw Error('InvalidIndex');
      const before=chats.size;
      const times=page.data.map(item=>add(org,item));
      offset+=times.length;
      if (!page.has_more || times.every(at=>at<since)) break;
      if (chats.size===before) throw Error('RepeatedPage');
    }
    const projects=await get(base+'/projects');
    if (!Array.isArray(projects)) throw Error('InvalidProjectIndex');
    for (const project of projects) {
      if (!claudeId(project.uuid)) throw Error('InvalidProjectIndex');
      const list=await get(base+'/projects/'+project.uuid+'/conversations');
      const items=Array.isArray(list) ? list : list.data;
      if (!Array.isArray(items)) throw Error('InvalidProjectIndex');
      for (const item of items) add(org,item,project.uuid);
    }
  }
  return [...chats.values()];
}

// Tool payloads and reasoning are separate block types and stay out of the text.
function claudeText(message) {
  const blocks=(message.content||[]).filter(b=>b?.type==='text' && typeof b.text==='string');
  return blocks.length ? blocks.map(b=>b.text).join('\n') : message.sender==='human' ? message.text||'' : '';
}

const claudeScheduled=message=>(message.content||[]).some(b=>b?.type==='injected_prompt_block' &&
  b.injection_source==='client_hidden_context' && /\bscheduled task\b/i.test(JSON.stringify(b.prompt)||''));

// Every branch counts, because an edited message was still sent. Each is paired with its latest reply.
function claudeChat(chat,id) {
  if (chat.uuid!==id || !Array.isArray(chat.chat_messages)) throw Error('InvalidChat');
  const replies=new Map(), messages=[];
  const sent=chat.chat_messages.filter(m=>m.sender==='human');
  for (const m of chat.chat_messages) {
    if (!['human','assistant'].includes(m.sender) || !claudeId(m.uuid) || !Number.isFinite(Date.parse(m.created_at)))
      throw Error('InvalidMessage');
    if (m.sender==='human' && m.truncated) throw Error('TruncatedMessage');
    const last=replies.get(m.parent_message_uuid);
    if (m.sender==='assistant' && claudeText(m).trim() && !(Date.parse(last?.created_at)>Date.parse(m.created_at)))
      replies.set(m.parent_message_uuid,m);
  }
  for (const m of sent) for (const [role,item] of [['user',m],['assistant',replies.get(m.uuid)]])
    if (item) messages.push({id:item.uuid,role,at:item.created_at,text:claudeText(item),automated:claudeScheduled(item)});
  return {id,title:chat.name,project:chat.project_uuid || null,messages};
}

async function claudeSync(api,get=claudeRequest,gap=1600) {
  const port=api.runtime.connectNative(claudeHost);
  let settle;
  port.onMessage.addListener(reply=>settle?.(reply));
  port.onDisconnect.addListener(()=>{void api.runtime.lastError;settle?.({ok:false,reason:'HostDisconnected'});});
  const send=async message=>{
    const reply=await new Promise(resolve=>{settle=resolve;port.postMessage(message);});
    if (!reply.ok) throw Error(reply.reason);
    return reply;
  };
  const rest=()=>new Promise(resolve=>setTimeout(resolve,gap));
  const reason=e=>/^[A-Za-z0-9]{1,42}$/.test(e.message) ? e.message : e.name;
  try {
    await send({kind:'claude'});
    const {uuid:user}=await get('/api/account');
    if (!claudeId(user)) throw Error('SignIn');
    const {since}=await send({kind:'window',user});
    const chats=await claudeInventory(get,since);
    const orgs=new Map(chats.map(c=>[c.id,c.org]));
    const {todo}=await send({kind:'start',user,chats});
    for (const id of todo) {
      await rest();
      let chat;
      try {
        chat=claudeChat(await get('/api/organizations/'+orgs.get(id)+'/chat_conversations/'+id+
          '?tree=True&rendering_mode=messages&render_all_tools=true'),id);
      } catch (e) {
        // One unreadable chat must not hold back the others. A lost session or a rate limit stops the run.
        if (['SignIn','HTTP403','HTTP429'].includes(e.message)) throw e;
        await send({kind:'skip',id,reason:reason(e),stack:e.stack});
        continue;
      }
      await send({kind:'chat',chat});
    }
    await send({kind:'finish'});
  } catch (e) {
    await send({kind:'error',reason:reason(e),stack:e.stack}).catch(()=>{});
  } finally {port.disconnect();}
}

if (typeof module!=='undefined') module.exports={claudeInventory,claudeChat,claudeSync};
