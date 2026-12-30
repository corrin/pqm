// Inspect only rendered messages. No navigation, clicks or storage of message text.
async function visibleMessages() {
  const rendered = [];
  const report = {state:'NoMessageLabels', labelled:0, outgoing:0, incoming:0,
    withText:0, withMessageId:0, withTimestamp:0, complete:0};
  for (const node of document.querySelectorAll('[aria-label]')) {
    const label = node.getAttribute('aria-label');
    const match = label.match(/\bsent\b[^\n]*?\b(\d{1,2}:\d{2})\b\s+(?:by\s+)?([^:\n]+):\s+([\s\S]+)/i);
    if (!match || !node.checkVisibility({visibilityProperty:true,opacityProperty:true})) continue;
    if (node.closest('[aria-hidden="true"]')) continue;
    const [, minute, author, body] = match;
    const id = node.closest('[data-message-id]')?.getAttribute('data-message-id');
    const row = node.closest('[role="row"]') || node;
    const time = row.querySelector('time[datetime]')?.getAttribute('datetime');
    const stamped = Boolean(time && /T\d\d:\d\d:\d\d/.test(time) && Number.isFinite(Date.parse(time)));
    const text = Boolean(body.trim() && node.innerText?.includes(body.trim()));
    report.labelled++;
    report[author.trim() === 'You' ? 'outgoing' : 'incoming']++;
    if (text) report.withText++;
    if (id) report.withMessageId++;
    if (stamped) report.withTimestamp++;
    if (text && id && stamped) report.complete++;
    if (text) rendered.push({row, minute, text:body.trim()});
  }
  if (!report.labelled) return report;
  report.state = 'VisibleLabelsOnly';
  if (!rendered.length) return report;
  // Clock labels repeat across days. Count collisions without assigning an ID by time.
  let db;
  try {
    const databases = (await indexedDB.databases()).filter(d=>/^reverb_v1_\d+$/.test(d.name));
    if (databases.length !== 1) return {...report,index:'UnavailableOrAmbiguous'};
    db = await new Promise((resolve,reject)=>{
      const request = indexedDB.open(databases[0].name);
      request.onupgradeneeded = ()=>request.transaction.abort();
      request.onsuccess = ()=>resolve(request.result);
      request.onerror = ()=>reject(request.error);
    });
    const ids = new Set(), minutes = new Map(), texts = new Set();
    await new Promise((resolve,reject)=>{
      const tx = db.transaction('message','readonly');
      tx.onabort = ()=>reject(tx.error);
      tx.oncomplete = resolve;
      const cursor = tx.objectStore('message').openCursor();
      cursor.onsuccess = ()=>{
        const item = cursor.result;
        if (!item) return;
        const {messageId,timestampMs,text,body} = item.value;
        if (typeof messageId !== 'string' || !Number.isSafeInteger(timestampMs)) {
          tx.abort();
          return;
        }
        ids.add(messageId);
        const date = new Date(timestampMs);
        const key = date.getHours()+':'+String(date.getMinutes()).padStart(2,'0');
        minutes.set(key,(minutes.get(key)||0)+1);
        for (const value of [text,body]) if (typeof value === 'string') texts.add(value.trim());
        item.continue();
      };
    });
    report.index = 'Checked';
    report.indexedIds = ids.size;
    report.textInIndex = rendered.filter(r=>texts.has(r.text)).length;
    report.nonUniqueMinutes = rendered.filter(r=>(minutes.get(r.minute.replace(/^0(?=\d)/,''))||0)>1).length;
    report.nativeIdInMarkup = rendered.filter(({row})=>
      [row,...row.querySelectorAll('*')].some(n=>[...n.attributes].some(a=>
        /^(?:id|data-message-id|href|data-id)$/.test(a.name) &&
        a.value.split(/\D+/).some(token=>ids.has(token))))).length;
  } catch {
    report.index = 'ReadFailed';
  } finally {
    db?.close();
  }
  return report;
}

if (typeof module !== 'undefined') module.exports = {visibleMessages};
