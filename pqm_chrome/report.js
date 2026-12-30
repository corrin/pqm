async function display() {
  const reports = await chrome.storage.local.get(['locked','idle','active']);
  document.querySelector('#results').textContent = Object.values(reports)
    .sort((a,b)=>b.started-a.started)
    .map(r=>[new Date(r.started).toLocaleString(),r.desktop+' → '+r.endDesktop,r.state,
      r.links ? r.links+' links ('+r.encryptedLinks+' encrypted paths)' : ''].join('  '))
    .join('\n') || 'Awaiting first check';
}
chrome.storage.onChanged.addListener(display);
display();

document.querySelector('#inspect').onclick = async () => {
  const output = document.querySelector('#coverage');
  try {
    const tabs = await chrome.tabs.query({url:'https://www.facebook.com/*'});
    if (tabs.length !== 1) {
      output.textContent = 'Expected one Facebook tab. Found '+tabs.length;
      return;
    }
    const [frame] = await chrome.scripting.executeScript({target:{tabId:tabs[0].id},func:visibleMessages});
    output.textContent = JSON.stringify(frame.result);
  } catch {
    output.textContent = 'Inspection unavailable';
  }
};
