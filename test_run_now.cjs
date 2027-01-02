const assert=require('node:assert/strict'), fs=require('node:fs'), test=require('node:test'), vm=require('node:vm');

test('every extension fires its own timers soon and keeps them hourly',async()=>{
  const timers={pqm_chrome:['messenger','claude'],chatgpt_chrome:['pqm'],strava_chrome:['strava']};
  for (const [dir,names] of Object.entries(timers)) {
    const worker=fs.readFileSync(dir+'/worker.js','utf8');
    for (const name of names) assert.match(worker,new RegExp(`alarms\\.create\\(['"]${name}['"], ?\\{periodInMinutes:60\\}`));
    const made={}, closed=[];
    const chrome={alarms:{getAll:async()=>names.map(name=>({name,periodInMinutes:60})),
      create:async(name,when)=>{made[name]={...when};}},
      tabs:{getCurrent:async()=>({id:4}),remove:async id=>closed.push(id)}};
    await vm.runInNewContext(fs.readFileSync(dir+'/run.js','utf8'),{chrome});
    assert.deepEqual(Object.keys(made),names);
    for (const when of Object.values(made)) assert.deepEqual(when,{delayInMinutes:.5,periodInMinutes:60});
    assert.deepEqual(closed,[4]);
  }
});
