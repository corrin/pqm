// Fires this extension's own timers in 30 seconds, the shortest delay Chrome allows, then hourly as before.
// A missing timer stays missing, so a source that lost its schedule fails the check.
(async () => {
  for (const {name, periodInMinutes} of await chrome.alarms.getAll())
    await chrome.alarms.create(name, {delayInMinutes:0.5, periodInMinutes});
  await chrome.tabs.remove((await chrome.tabs.getCurrent()).id);
})();
