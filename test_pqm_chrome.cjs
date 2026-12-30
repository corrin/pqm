const test = require('node:test');
const assert = require('node:assert/strict');
const {withWindow, probe, inbox} = require('./pqm_chrome/worker.js');
const {visibleMessages,earlierMessages} = require('./pqm_chrome/content.js');

test('visible check targets only the selected site and refuses multiple tabs',async ()=>{
  const fs = require('node:fs');
  const vm = require('node:vm');
  const controls = {'#facebook':{},'#messenger':{},'#earlier':{},'#results':{},'#coverage':{}};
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
  assert.deepEqual(queries.sort(),require('./pqm_chrome/manifest.json').host_permissions.slice().sort());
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

test('locked check opens only the Messenger menu and saves aggregate counts',async ()=>{
  const {api,tabs,session,local}=fixture();
  let clicks=0;
  const control = visible=>({
    closest(selector){return selector.includes('button') ? this : null;},
    checkVisibility:()=>visible,getAttribute:()=>null,
    click:()=>{assert.ok(visible);clicks++;}
  });
  global.location=new URL('https://www.facebook.com/');
  global.document={
    querySelector:()=>null,
    querySelectorAll:q=>q.startsWith('button,') ? [] : q.startsWith('a[') ?
      ['/messages/t/123','/messages/t/123/?x','/messages/e2ee/t/456','/messages/requests/']
        .map(path=>({href:location.origin+path})) :
      [control(false),control(true)]
  };
  await probe(api);
  assert.equal(clicks,1);
  assert.equal(local.locked.links,2);
  assert.equal(local.locked.encryptedLinks,1);
  assert.equal(local.locked.endDesktop,'locked');
  assert.deepEqual(Object.keys(local.locked).sort(),['desktop','encryptedLinks','endDesktop','finished','links','started','state']);
  assert.deepEqual(session,{});
  assert.deepEqual(tabs,[{id:1,windowId:1}]);
});

test('a PIN prompt takes precedence over visible conversation links',async ()=>{
  global.location=new URL('https://www.facebook.com/');
  global.document={
    querySelector:q=>q.startsWith('[role="dialog"]') ? global.document : null,
    querySelectorAll:q=>q.startsWith('button,') ? [{textContent:'Forgot PIN?'}] :
      [{href:'https://www.facebook.com/messages/e2ee/t/123'}]
  };
  assert.deepEqual(await inbox(),{state:'RestorePrompt',links:1,encryptedLinks:1});
});

test('a login screen or thread redirect never triggers a click',async ()=>{
  global.location=new URL('https://www.facebook.com/login');
  global.document={querySelector:()=>null};
  assert.equal((await inbox()).state,'SignIn');
  global.location=new URL('https://www.facebook.com/messages/t/123');
  assert.equal((await inbox()).state,'UnexpectedPage');
});

test('a throttled background page reports missing navigation before window timeout',async t=>{
  let now=0;
  t.mock.method(Date,'now',()=>now);
  t.mock.method(global,'setTimeout',fn=>{now+=1000;fn();});
  global.location=new URL('https://www.facebook.com/');
  global.document={querySelector:()=>null,querySelectorAll:()=>[]};
  assert.equal((await inbox()).state,'NavigationUnavailable');
  assert.equal(now,11000);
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
    saved=local.locked?.state==='ThreadLinksVisible';
    await remove(id);
  };
  api.scripting.executeScript=async ()=>[{result:{state:'ThreadLinksVisible',links:2}}];
  await probe(api);
  assert.ok(saved);
  assert.equal(tabs.length,0);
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
