const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const handlers = {};
const messages = [];
const event = name => ({ addListener(fn) { handlers[name]=fn; } });
const chrome = {
  runtime: {
    onInstalled:event("install"),onStartup:event("startup"),
    async sendNativeMessage(host, message) {
      assert.equal(host,"nz.pqm.strava");
      messages.push(message);
      return {ok:true, count:message.rows?.length};
    }
  },
  action: {onClicked:event("click"),setBadgeText(){},setTitle(){}},
  alarms: {onAlarm:event("alarm"),create(){}},
  storage: {session:{kept:{},async get(){ return this.kept; },async set(values){ Object.assign(this.kept,values); }}}
};
const item = {id:4, sport_type:"Ride", start_time:"2026-12-15T00:00:00+0000",elapsed_time_raw:35};
async function fetch(url, options) {
  assert.equal(options.credentials,"include");
  assert.ok(url.startsWith("https://www.strava.com/"));
  const page = url.endsWith("page=1") ? [{...item,description:"private"}] :
    [{...item,id:2,start_time:"2026-12-11T00:00:00+0000"}];
  return {ok:true,status:200,json:async()=>url.endsWith("current") ? {currentAthlete:{id:7}} : {models:page}};
}
const context = vm.createContext({chrome,fetch,URL,setTimeout:fn=>fn()});
vm.runInContext(fs.readFileSync("strava_chrome/worker.js","utf8"),context);
(async()=>{
  await handlers.click();
  assert.equal(messages[0].enrol,true);
  assert.deepEqual(JSON.parse(JSON.stringify(messages[1].rows)),[item]);
  const closed = [];
  const page = (url, restores) => {
    let open = false;
    chrome.windows = {create:async()=>{ open = true; return {id:9,tabs:[{id:5}]}; },remove:async id=>closed.push(id)};
    chrome.tabs = {get:async()=>({status:"complete",url})};
    context.fetch = async(path, options)=>open && restores ? fetch(path, options) :
      {ok:true,status:200,json:async()=>({currentAthlete:null})};
  };
  page("https://www.strava.com/dashboard", true);
  await handlers.click();
  assert.equal(messages.at(-1).kind,"batch");
  page("https://www.strava.com/login", false);
  await handlers.click();
  assert.equal(messages.at(-1).reason,"SignIn");
  page("https://www.strava.com/dashboard", false);
  await handlers.click();
  assert.equal(messages.at(-1).reason,"InvalidData");
  assert.deepEqual(closed,[9,9,9]);
  context.fetch = async()=>({status:401});
  await handlers.click();
  assert.equal(messages.at(-1).reason,"SignIn");
  assert.match(messages.at(-1).stack,/^EndedWhileChromeOpen\nError/);
  chrome.storage.session.kept = {};
  await handlers.click();
  assert.match(messages.at(-1).stack,/^SignedOutSinceChromeStart\nError/);
  console.log("Account check, paging, cutoff, field selection, restored login and signed-out response passed");
})().catch(err=>{console.error(err);process.exitCode=1;});
