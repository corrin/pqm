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
  alarms: {onAlarm:event("alarm"),create(){}}
};
const item = {id:4, sport_type:"Ride", start_time:"2026-12-15T00:00:00+0000",elapsed_time_raw:35};
async function fetch(url, options) {
  assert.equal(options.credentials,"include");
  assert.ok(url.startsWith("https://www.strava.com/"));
  const page = url.endsWith("page=1") ? [{...item,description:"private"}] :
    [{...item,id:2,start_time:"2026-12-11T00:00:00+0000"}];
  return {ok:true,status:200,json:async()=>url.endsWith("current") ? {currentAthlete:{id:7}} : {models:page}};
}
const context = vm.createContext({chrome,fetch,setTimeout:fn=>fn()});
vm.runInContext(fs.readFileSync("strava_chrome/worker.js","utf8"),context);
(async()=>{
  await handlers.click();
  assert.equal(messages[0].enrol,true);
  assert.deepEqual(JSON.parse(JSON.stringify(messages[1].rows)),[item]);
  let renewed = false;
  context.fetch = async(url, options)=>{
    if (url.endsWith("/dashboard")) { renewed = true; return {status:200}; }
    return renewed ? fetch(url, options) : {ok:true,status:200,json:async()=>({currentAthlete:null})};
  };
  await handlers.click();
  assert.equal(messages.at(-1).kind,"batch");
  context.fetch = async()=>({ok:true,status:200,json:async()=>({currentAthlete:null})});
  await handlers.click();
  assert.equal(messages.at(-1).reason,"SignIn");
  context.fetch = async()=>({status:401});
  await handlers.click();
  assert.equal(messages.at(-1).reason,"SignIn");
  console.log("Account check, paging, cutoff, field selection and signed-out response passed");
})().catch(err=>{console.error(err);process.exitCode=1;});
