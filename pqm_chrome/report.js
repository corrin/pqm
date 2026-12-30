async function display() {
  const reports = await chrome.storage.local.get(['locked','idle','active']);
  document.querySelector('#results').textContent = Object.values(reports)
    .sort((a,b)=>b.started-a.started)
    .map(r=>[new Date(r.started).toLocaleString(),r.desktop+' → '+r.endDesktop,r.state,
      r.recent===undefined ? '' : r.recent+' in window, '+r.added+' added, '+r.pending+' pending'].join('  '))
    .join('\n') || 'Awaiting first check';
}
chrome.storage.onChanged.addListener(display);
display();
for (const kind of ['replay','incoming']) document.querySelector('#'+kind).onclick = async () => {
  const output=document.querySelector('#verification');
  output.textContent='Checking a previously collected message';
  const result=await chrome.runtime.sendMessage(kind);
  output.textContent=JSON.stringify(result);
};

async function inspectSite(site, func=visibleMessages) {
  const output = document.querySelector('#coverage');
  output.textContent = 'Checking '+site;
  try {
    const tabs = await chrome.tabs.query({url:'https://www.'+site+'/*'});
    if (tabs.length !== 1) {
      output.textContent = 'Expected one '+site+' tab. Found '+tabs.length;
      return;
    }
    const [frame] = await chrome.scripting.executeScript({target:{tabId:tabs[0].id},func});
    output.textContent = JSON.stringify(frame.result);
  } catch {
    output.textContent = 'Inspection unavailable';
  }
}
document.querySelector('#facebook').onclick = () => inspectSite('facebook.com');
document.querySelector('#messenger').onclick = () => inspectSite('messenger.com');
document.querySelector('#earlier').onclick = () => inspectSite('messenger.com',earlierMessages);
