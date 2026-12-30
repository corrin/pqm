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
