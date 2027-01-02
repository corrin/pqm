const cutoff = Date.parse("2026-12-15T00:00:00+13:00");
const host = "nz.pqm.strava";
let active;

async function request(path) {
  const response = await fetch("https://www.strava.com" + path, {
    credentials: "include", redirect: "manual", cache: "no-store",
    headers: {"X-Requested-With":"XMLHttpRequest", Accept:"application/json"}
  });
  if (response.status === 401 || response.type === "opaqueredirect") throw Error("SignIn");
  if (!response.ok) throw Error("RequestFailed");
  return response.json();
}

// Only a real page load restores a remembered login. It lands on /login when there is none.
async function openPage() {
  const page = await chrome.windows.create({url:"https://www.strava.com/dashboard", focused:false, type:"popup"});
  try {
    for (let i = 0; i < 40; i++) {
      await new Promise(resolve => setTimeout(resolve, 500));
      const tab = await chrome.tabs.get(page.tabs[0].id);
      if (tab.status !== "complete" || !tab.url?.startsWith("https://www.strava.com/")) continue;
      if (new URL(tab.url).pathname.startsWith("/login")) throw Error("SignIn");
      return;
    }
    throw Error("RequestFailed");
  } finally {
    await chrome.windows.remove(page.id);
  }
}

async function sync(enrol) {
  const until = new Date().toISOString();
  let result;
  try {
    let {currentAthlete} = await request("/frontend/athletes/current");
    if (!currentAthlete) {
      await openPage();
      ({currentAthlete} = await request("/frontend/athletes/current"));
      if (!currentAthlete) throw Error("InvalidData");
    }
    if (!Number.isSafeInteger(currentAthlete?.id)) throw Error("SignIn");
    const athlete = String(currentAthlete.id);
    const check = await chrome.runtime.sendNativeMessage(host, {kind:"check", athlete, enrol});
    if (!check.ok) throw Error("WrongAccount");
    await chrome.storage.session.set({signedIn:true});
    const rows = [];
    let count = 0;
    for (let page = 1; ; page++) {
      await new Promise(resolve => setTimeout(resolve, 2500));
      const {models, total} = await request("/athlete/training_activities?page=" + page);
      if (!Array.isArray(models)) throw Error("InvalidData");
      let older = false;
      for (const m of models) {
        const at = Date.parse(m.start_time);
        if (!Number.isFinite(at) || !Number.isSafeInteger(m.id)) throw Error("InvalidData");
        if (at < cutoff) older = true;
        else if (at < Date.parse(until)) rows.push({
          id:m.id, start_time:m.start_time, sport_type:m.sport_type,
          elapsed_time_raw:m.elapsed_time_raw
        });
      }
      count += models.length;
      if (older || !models.length || (Number.isInteger(total) && count >= total)) break;
      if (page >= 200) throw Error("Incomplete");
    }
    result = await chrome.runtime.sendNativeMessage(host, {kind:"batch", athlete, until, rows});
  } catch (e) {
    const reason = ["SignIn","WrongAccount","InvalidData","Incomplete"].includes(e.message) ?
      e.message : "RequestFailed";
    result = {ok:false, reason};
    let stack = e.stack;
    if (reason === "SignIn") {
      // Chrome empties session storage when it restarts. This separates a login lost in a restart from one Strava ended.
      const {signedIn} = await chrome.storage.session.get("signedIn");
      stack = (signedIn ? "EndedWhileChromeOpen" : "SignedOutSinceChromeStart") + "\n" + stack;
    }
    await chrome.runtime.sendNativeMessage(host, {kind:"error", reason, until, stack}).catch(() => {});
  }
  await chrome.action.setBadgeText({text:result.ok ? "OK" : "!"});
  await chrome.action.setTitle({title:result.ok ? "PQM synced " + result.count + " activities" :
    "PQM Strava: " + result.reason});
}

function run(enrol = false) {
  if (!active) active = sync(enrol).finally(() => { active = null; });
  return active;
}

const schedule = () => chrome.alarms.create("strava", {periodInMinutes:60});

chrome.alarms.onAlarm.addListener(() => run());
chrome.runtime.onStartup.addListener(() => { schedule(); run(); });
chrome.runtime.onInstalled.addListener(() => { schedule(); run(); });
chrome.action.onClicked.addListener(() => run(true));
