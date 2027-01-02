const test=require('node:test');
const assert=require('node:assert/strict');
const {claudeInventory,claudeChat,claudeSync}=require('./pqm_chrome/claude.js');

const since=Date.parse('2026-12-15T00:00:00Z');
const text=t=>[{type:'text',text:t}];
const human=(uuid,at,body,extra={})=>({uuid,sender:'human',created_at:at,content:text(body),...extra});
const answer=(uuid,parent,at,body)=>({uuid,sender:'assistant',parent_message_uuid:parent,created_at:at,content:text(body)});

function account(pages,chats={}) {
  const asked=[];
  const get=async path=>{
    asked.push(path);
    if (path==='/api/account') return {uuid:'user'};
    if (path==='/api/organizations') return [{uuid:'org',capabilities:['chat']},{uuid:'api',capabilities:['api']}];
    if (path.endsWith('/projects')) return [{uuid:'proj'}];
    if (path.endsWith('/projects/proj/conversations')) return [{uuid:'p1',updated_at:'2026-12-31T00:00:00Z'}];
    const page=/conversations_v2.*offset=(\d+)/.exec(path);
    if (page) return pages[Number(page[1])];
    const chat=chats[/chat_conversations\/([^?]+)/.exec(path)[1]];
    if (chat instanceof Error) throw chat;
    return chat;
  };
  return {get,asked};
}

test('listing stops at the window, includes Projects and skips organisations without chat',async()=>{
  const {get,asked}=account({
    0:{data:[{uuid:'a',updated_at:'2027-01-01T00:00:00Z'}],has_more:true},
    1:{data:[{uuid:'old',updated_at:'2026-11-01T00:00:00Z'}],has_more:true}});
  const found=await claudeInventory(get,since);
  assert.deepEqual(found.map(c=>[c.id,c.project]),[['a',null],['old',null],['p1','proj']]);
  assert.ok(!asked.some(p=>p.includes('/api/organizations/api') || p.includes('offset=2')));
});

test('a repeated page or an unknown shape fails instead of passing as empty',async()=>{
  const page={data:[{uuid:'a',updated_at:'2027-01-01T00:00:00Z'}],has_more:true};
  await assert.rejects(claudeInventory(account({0:page,1:page}).get,since),/RepeatedPage/);
  await assert.rejects(claudeInventory(account({0:{items:[]}}).get,since),/InvalidIndex/);
});

test('every branch is kept with its latest visible reply',()=>{
  const {messages,project}=claudeChat({uuid:'a',name:'T',project_uuid:'proj',chat_messages:[
    human('u1','2027-01-01T01:00:00.123456Z','first'),
    answer('r1','u1','2027-01-01T01:00:05Z','old answer'),
    {...answer('r2','u1','2027-01-01T01:00:09Z','new answer'),content:[{type:'thinking',thinking:'private'},
      {type:'tool_result',text:'payload'},...text('new answer')]},
    human('u2','2027-01-01T01:02:00Z','edited'),
    {uuid:'u3',sender:'human',created_at:'2027-01-01T01:03:00Z',content:[
      {type:'injected_prompt_block',injection_source:'client_hidden_context',prompt:'This is a scheduled task'},...text('auto')]}
  ]},'a');
  assert.equal(project,'proj');
  assert.deepEqual(messages.map(m=>[m.id,m.role,m.text,m.automated]),[['u1','user','first',false],
    ['r2','assistant','new answer',false],['u2','user','edited',false],['u3','user','auto',true]]);
  assert.equal(messages[0].at,'2027-01-01T01:00:00.123456Z');
  assert.throws(()=>claudeChat({uuid:'b',chat_messages:[]},'a'),/InvalidChat/);
});

function host(todo) {
  const sent=[]; let listen;
  return {sent,api:{runtime:{connectNative:()=>({disconnect(){},onDisconnect:{addListener(){}},
    onMessage:{addListener:f=>{listen=f;}},
    postMessage:m=>{sent.push(m);setImmediate(()=>listen({ok:true,...(m.kind==='window'?{since}:m.kind==='start'?{todo}:{})}));}})}}};
}

test('one unreadable chat is reported and the others still arrive',async()=>{
  const pages={0:{data:['a','b'].map(uuid=>({uuid,updated_at:'2027-01-01T00:00:00Z'})),has_more:false}};
  const {api,sent}=host(['a','b']);
  await claudeSync(api,account(pages,{a:Error('HTTP500'),
    b:{uuid:'b',chat_messages:[human('u','2027-01-01T00:00:00Z','hi')]}}).get,0);
  assert.deepEqual(sent.map(m=>m.kind),['claude','window','start','skip','chat','finish']);
  assert.deepEqual([sent[3].id,sent[3].reason],['a','HTTP500']);
});

test('a lost sign-in or a rate limit ends the run with its reason',async()=>{
  const pages={0:{data:[{uuid:'a',updated_at:'2027-01-01T00:00:00Z'}],has_more:false}};
  for (const reason of ['SignIn','HTTP429']) {
    const {api,sent}=host(['a']);
    await claudeSync(api,account(pages,{a:Error(reason)}).get,0);
    const {stack,...last}=sent.at(-1);
    assert.deepEqual(last,{kind:'error',reason});
    assert.match(stack,new RegExp('^Error: '+reason));
  }
});
