const test=require('node:test');
const assert=require('node:assert/strict');
const {withWindow}=require('./pqm_chrome/worker.js');
const {claude,claudePage,claudeDownload}=require('./pqm_chrome/claude.js');

const emitter=()=>{
  const fns=new Set();
  return {addListener:f=>fns.add(f),removeListener:f=>fns.delete(f),emit:v=>[...fns].forEach(f=>f(v)),fns};
};

function browser(jobs,frame=()=>({ok:true})) {
  const log=[], replies=[], onMessage=emitter(), onDisconnect=emitter(), store={};
  const created=emitter(), changed=emitter();
  const api={
    idle:{queryState:async()=> 'locked'},
    runtime:{connectNative:()=>({onMessage,onDisconnect,disconnect:()=>log.push('disconnect'),
      postMessage:m=>{replies.push(m);
        setImmediate(()=>jobs.length ? onMessage.emit(jobs.shift()) : onDisconnect.emit());}})},
    storage:{session:{get:async k=>({[k]:store[k]}),set:async v=>Object.assign(store,v),remove:async k=>{delete store[k];}}},
    windows:{create:async o=>{log.push('open '+o.focused);return {id:1,tabs:[{id:9}]};}},
    tabs:{query:async()=>[{id:9}],get:async()=>({status:'complete'}),remove:async()=>log.push('close'),
      update:async(id,{url})=>{
        log.push('go '+url);
        if (url.includes('/export/')) {
          created.emit({id:1,url:'https://example.org/other.zip'});
          created.emit({id:2,url});
          changed.emit({id:1,state:{current:'complete'}});
          changed.emit({id:2,state:{current:'complete'}});
        }
      }},
    downloads:{onCreated:created,onChanged:changed,search:async({id})=>[{filename:'/d/'+id+'.zip'}]},
    scripting:{executeScript:async({args})=>[{result:frame(...args)}]}
  };
  return {api,log,replies,created,changed};
}

test('an idle schedule opens no window',async()=>{
  const b=browser([{step:'done'}]);
  await claude(b.api,withWindow);
  assert.deepEqual(b.log,['disconnect']);
  assert.deepEqual(b.replies,[{kind:'claude',desktop:'locked'}]);
});

test('a full export runs unfocused and closes its window',async()=>{
  const link='https://claude.ai/export/abc';
  const b=browser([{step:'range'},{step:'export'},{step:'code',code:'12345678'},{step:'download',link},{step:'done'}]);
  await claude(b.api,withWindow);
  assert.equal(b.log[0],'open false');
  assert.deepEqual(b.log.slice(-2),['close','disconnect']);
  assert.deepEqual(b.replies.slice(1),[{ok:true},{ok:true},{ok:true},{ok:true,path:'/d/2.zip'}]);
  assert.equal(b.created.fns.size+b.changed.fns.size,0);
});

test('a page failure reaches Python and a dead host still closes the window',async()=>{
  const b=browser([{step:'range'}],()=>({error:'ClaudeSignInRequired'}));
  await claude(b.api,withWindow);
  assert.deepEqual(b.replies[1],{error:'ClaudeSignInRequired'});
  assert.ok(b.log.includes('close'));
});

test('an unavailable download fails with a fixed reason',async()=>{
  const b=browser([]);
  b.api.tabs.update=async()=>{};
  b.api.scripting.executeScript=async()=>{throw Error('gone');};
  await assert.rejects(claudeDownload(b.api,withWindow,'https://claude.ai/export/x',{start:5}),/ClaudeDownloadUnavailable/);
});

test('page steps stop at a sign-in page or another site',async()=>{
  global.document={querySelectorAll:()=>[]};
  global.location=new URL('https://claude.ai/login');
  assert.equal((await claudePage('export')).error,'ClaudeSignInRequired');
  global.location=new URL('https://example.org/');
  assert.equal((await claudePage('export')).error,'ClaudeWrongPage');
});

test('date segments take the short way round and survive a missed press',async()=>{
  const node=(attrs,textContent='')=>({textContent,disabled:false,labels:[],focus(){},click(){},
    getAttribute:k=>attrs[k]??null,setAttribute:(k,v)=>{attrs[k]=v;}});
  const ids={}, spins=[], max={year:9999,month:12,day:31};
  let presses=0;
  for (const bound of ['From','To']) {
    ids[bound]=node({},bound);
    for (const [unit,value] of [['year',2026],['month',12],['day',2]]) {
      const id=bound+unit;
      const n=node({'aria-label':unit+', ','aria-labelledby':id+' '+bound,'aria-valuenow':String(value),'aria-valuemax':String(max[unit])},String(value));
      n.dispatchEvent=e=>{
        if (++presses===2) return;
        const next=Number(n.getAttribute('aria-valuenow'))+(e.key==='ArrowUp'?1:-1);
        n.setAttribute('aria-valuenow',String((next-1+max[unit])%max[unit]+1));
      };
      ids[id]=n; spins.push(n);
    }
  }
  global.KeyboardEvent=class {constructor(type,o){Object.assign(this,o);}};
  global.location=new URL('https://claude.ai/new');
  global.document={getElementById:id=>ids[id]||null,querySelectorAll:q=>
    q.includes('spinbutton') ? spins : q.includes('radio') ? [node({'aria-label':'Custom'})] : [node({},'Export')]};
  assert.deepEqual(await claudePage('range',{from:'2027-01-30',to:'2027-01-31'}),{ok:true});
  assert.deepEqual(spins.map(n=>Number(n.getAttribute('aria-valuenow'))),[2027,1,30,2027,1,31]);
  assert.equal(presses,10);
});

test('a refused download reports the server status',async()=>{
  const b=browser([]);
  b.api.tabs.update=async()=>{};
  b.api.scripting.executeScript=async()=>[{result:{status:410,where:'export',text:'used'}}];
  await assert.rejects(claudeDownload(b.api,withWindow,'https://claude.ai/export/x',{start:5}),
    e=>e.message==='ClaudeDownloadHttp410' && e.detail==='export: used');
});
