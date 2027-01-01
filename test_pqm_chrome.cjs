const test = require('node:test');
const assert = require('node:assert/strict');
const {withWindow, sync} = require('./pqm_chrome/worker.js');
const {selectReadChat,renderedThread}=require('./pqm_chrome/sync.js');
const {visibleMessages,earlierMessages} = require('./pqm_chrome/content.js');

test('visible check targets only the selected site and refuses multiple tabs',async ()=>{
  const fs = require('node:fs');
  const vm = require('node:vm');
  const controls = {'#facebook':{},'#messenger':{},'#earlier':{},'#results':{},'#coverage':{},'#replay':{},'#incoming':{}};
  const queries=[], checked=[];
  const chrome = {
    storage:{onChanged:{addListener(){}},local:{get:async()=>({})}},
    tabs:{query:async ({url})=>{
      queries.push(url);
      return url==='https://www.messenger.com/*' ? [{id:7}] : [{id:4},{id:5}];
    }},
    scripting:{executeScript:async ({target})=>{
      checked.push(target.tabId);
      return [{result:{state:'NoMessageLabels'}}];
    }}
  };
  vm.runInNewContext(fs.readFileSync(require.resolve('./pqm_chrome/report.js'),'utf8'),
    {chrome,visibleMessages,earlierMessages,document:{querySelector:key=>controls[key]}});
  await controls['#messenger'].onclick();
  assert.match(controls['#coverage'].textContent,/NoMessageLabels/);
  await controls['#facebook'].onclick();
  assert.match(controls['#coverage'].textContent,/Found 2/);
  assert.deepEqual(checked,[7]);
  assert.deepEqual(queries.sort(),require('./pqm_chrome/manifest.json').host_permissions
    .filter(site=>!site.includes('claude.ai')).sort());
});

test('scroll requires a standalone thread and a single message list',async ()=>{
  global.location=new URL('https://www.messenger.com/');
  assert.equal((await earlierMessages()).state,'SelectConversation');
  global.location=new URL('https://www.messenger.com/e2ee/t/123/');
  const item=()=>({getAttribute:()=> 'Message sent at 12:01',closest:()=>null,checkVisibility:()=>true,
    parentElement:{scrollHeight:900,clientHeight:200,scrollTop:500,isConnected:true}});
  const first=item(), second=item();
  global.getComputedStyle=()=>({overflowY:'auto'});
  global.document={querySelectorAll:()=>[first,second]};
  assert.equal((await earlierMessages()).state,'NoUniqueMessageList');
  assert.equal(first.parentElement.scrollTop,500);
  global.document.querySelectorAll=()=>[first];
  const result=earlierMessages();
  first.parentElement.scrollHeight=1200;
  assert.equal((await result).state,'ListGrew');
  assert.equal(first.parentElement.scrollTop,0);
});

test('content check returns counts only and rejects ambiguous message databases',async ()=>{
  function node(author,visible=true) {
    return {getAttribute:()=> 'Message, sent at 21:16 by '+author+': private sample',
      checkVisibility:()=>visible,closest:()=>null,querySelector:()=>null,innerText:'private sample'};
  }
  global.document={querySelectorAll:()=>[node('You'),node('Friend'),node('Hidden',false)]};
  global.indexedDB={databases:async()=>[{name:'reverb_v1_12'},{name:'reverb_v1_34'}]};
  assert.deepEqual(await visibleMessages(),{state:'VisibleLabelsOnly',labelled:2,outgoing:1,incoming:1,
    withText:2,withMessageId:0,withTimestamp:0,complete:0,index:'UnavailableOrAmbiguous'});
});

test('two local records at one clock minute cannot identify the visible message',async ()=>{
  const row={getAttribute:()=> 'Message, sent at 09:05 by You: example',
    checkVisibility:()=>true,closest:()=>null,querySelector:()=>null,innerText:'example',
    attributes:[],querySelectorAll:()=>[]};
  global.document={querySelectorAll:()=>[row]};
  let closed=false;
  const db={
    close:()=>{closed=true;},
    transaction:(store,mode)=>{
      assert.equal(store,'message');
      assert.equal(mode,'readonly');
      const tx={objectStore:name=>{
        assert.equal(name,'message');
        return {openCursor:()=>{
          const req={};
          let day=1;
          function next() {
            if (day>2) return tx.oncomplete();
            req.result={value:{messageId:String(day),timestampMs:new Date(2026,0,day++,9,5).getTime()},
              continue:()=>queueMicrotask(next)};
            req.onsuccess();
          }
          queueMicrotask(next);
          return req;
        }};
      }};
      return tx;
    }
  };
  global.indexedDB={databases:async()=>[{name:'reverb_v1_12'}],open:()=>{
    const req={result:db};
    queueMicrotask(()=>req.onsuccess());
    return req;
  }};
  const result=await visibleMessages();
  assert.equal(result.indexedIds,2);
  assert.equal(result.nonUniqueMinutes,1);
  assert.equal(result.complete,0);
  assert.equal(result.nativeIdInMarkup,0);
  assert.ok(closed);
});

function fixture() {
  const tabs = [{id:1,windowId:1}];
  const session = {}, local = {};
  let id = 1;
  const api = {
    windows:{create:async opts=>{
      assert.equal(opts.focused,false);
      const tab = {id:++id,windowId:id,status:'complete'};
      tabs.push(tab);
      return {id,tabs:[tab]};
    }},
    tabs:{
      get:async id=>tabs.find(t=>t.id===id),
      update:async (id,props)=>Object.assign(await api.tabs.get(id),props),
      query:async ({windowId})=>tabs.filter(t=>t.windowId===windowId),
      remove:async id=>{assert.ok(id>1); tabs.splice(tabs.findIndex(t=>t.id===id),1);}
    },
    storage:{session:{get:async ()=>session,set:async v=>Object.assign(session,v),
      remove:async key=>delete session[key]},local:{set:async v=>Object.assign(local,v)}},
    idle:{queryState:async ()=>'locked'},
    action:{setTitle:async ()=>{},setBadgeText:async ()=>{}},
    scripting:{executeScript:async ({func})=>[{result:await func()}]}
  };
  return {api,tabs,session,local};
}

test('unread or ambiguous conversations are never opened',async ()=>{
  global.location=new URL('https://www.messenger.com/');
  const link={origin:location.origin,pathname:'/e2ee/t/123/',innerText:'Friend\nUnread',
    closest:()=>null,checkVisibility:()=>true,querySelectorAll:()=>[],click:()=>assert.fail()};
  global.document={querySelectorAll:()=>[link]};
  assert.equal((await selectReadChat('Friend')).state,'Unread');
  global.document.querySelectorAll=()=>[link,{...link,pathname:'/t/234/'}];
  assert.equal((await selectReadChat('Friend')).state,'UnknownPeer');
});

test('message capture refuses redirected pages and requires labelled text',()=>{
  global.location=new URL('https://www.messenger.com/e2ee/t/123/');
  global.document={querySelectorAll:()=>[{getAttribute:()=> 'Message sent Friday 7:12 by You: Test',
    closest:()=>null,checkVisibility:()=>true}]};
  assert.equal(renderedThread('/t/234').state,'WrongPage');
  assert.deepEqual(renderedThread('/e2ee/t/123').messages,[{author:'You',clock:'07:12',text:'Test'}]);
});

test('failure and timeout leave other tabs alone',async ()=>{
  const {api,tabs,session}=fixture();
  await assert.rejects(withWindow(api,'a','url',async id=>{
    tabs.push({windowId:id,id:99});
    throw Error('failure');
  }),/failure/);
  await assert.rejects(withWindow(api,'a','url',()=>new Promise(()=>{}),{timeout:5}),/Timeout/);
  assert.deepEqual(tabs.map(t=>t.id),[1,99]);
  assert.deepEqual(session,{});
});

test('a windowless start records the report before closing the last tab',async ()=>{
  const {api,tabs,local}=fixture();
  tabs.length=0;
  const remove=api.tabs.remove;
  let saved=false;
  api.tabs.remove=async id=>{
    saved=local.locked?.state==='Synced';
    await remove(id);
  };
  global.snapshotIndex=()=>({groups:[],account:'1'});
  api.runtime={sendNativeMessage:async (_,msg)=>msg.kind==='plan'?{jobs:[]}:{recent:2,added:0,pending:0}};
  await sync(api);
  assert.ok(saved);
  assert.equal(tabs.length,0);
});

test('an unread chat reaches the native host as pending without opening it',async ()=>{
  const {api,tabs,local}=fixture();
  global.snapshotIndex=()=>({groups:[[['7',1000]]],account:'1'});
  global.selectReadChat=()=>({state:'Unread'});
  const calls=[];
  api.runtime={sendNativeMessage:async (host,msg)=>{
    assert.equal(host,'nz.pqm.messenger');
    calls.push(msg.kind);
    if (msg.kind==='plan') return {jobs:[{chat:'2',peer:'Friend',need:2}]};
    assert.deepEqual(msg.captures,{'2':{state:'Unread'}});
    return {recent:1,added:0,pending:1,error:'Unread'};
  }};
  await sync(api);
  assert.deepEqual(calls,['plan','finish']);
  assert.equal(local.locked.state,'Unread');
  assert.equal(local.locked.pending,1);
  assert.equal(tabs.length,1);
});

test('reclaims interrupted job and keeps concurrent jobs separate',async ()=>{
  const {api,tabs,session}=fixture();
  session.a={key:'a',windowId:99,tabId:99};
  tabs.push({id:99,windowId:99});
  await withWindow(api,'a','url',async id=>{
    await withWindow(api,'b','url',async second=>assert.notEqual(second,id));
    assert.deepEqual(tabs.map(t=>t.id),[1,id]);
  });
  assert.equal(tabs.length,1);
});
