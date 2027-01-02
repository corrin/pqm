"""Chrome native host for the enrolled Messenger.com account."""
from contextlib import redirect_stdout
from datetime import UTC, datetime
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import shlex
import struct
import sys
from zoneinfo import ZoneInfo

import httpx

from collector import ROOT, Writer, chrome_root
from messenger_sync import STATE, START_MS, deliver, digest, event, require
from pqm_runtime import private_text, save_private

HOST = 'nz.pqm.messenger'
STATUS = ROOT/'messenger-status.json'
WINDOW = 48*3600*1000
NZ = ZoneInfo('Pacific/Auckland')


def origin():
    directory = Path(__file__).resolve().with_name('pqm_chrome')
    key = sha256(str(directory).encode()).hexdigest()[:32]
    return 'chrome-extension://'+''.join(chr(97+int(x,16)) for x in key)+'/'


def install():
    target = chrome_root()/'NativeMessagingHosts'
    target.mkdir(exist_ok=True,parents=True)
    entry = ROOT/'messenger-native-host'
    entry.write_text('#!/bin/sh\nexec '+shlex.join([sys.executable,str(Path(__file__).resolve())])+' "$@"\n')
    entry.chmod(0o700)
    (target/(HOST+'.json')).write_text(json.dumps(dict(name=HOST,description='PQM Messenger',
        path=str(entry),type='stdio',allowed_origins=[origin()])))


def first_anchor(job):
    rows=job['entries']
    first=next(i for i,(mid,_) in enumerate(rows) if mid in job['missing'])
    while first and rows[first-1][1]//60000 == rows[first][1]//60000:
        first-=1
    return first-1


def plan(state, snapshot, now):
    require(snapshot['account']==state['owner'],'AccountMismatch')
    known = state['known']
    cutoff = max(START_MS,min(now-WINDOW,state.get('through',now)))
    work = []
    observed = set()
    active = set()
    pending = dict(state['pending'])
    verified = set()
    for group in snapshot['groups']:
        chats = set()
        entries = sorted(group,key=lambda x:x[1])
        missing = []
        for mid,ms in entries:
            require(isinstance(mid,str) and mid.isdigit() and mid not in observed
                    and type(ms) is int and 0<ms<=now+300000,'InvalidIndex')
            observed.add(mid)
            if ms>=cutoff:
                active.add(mid)
            if mid in known:
                chat,stamp,_,_ = known[mid]
                require(stamp//1000==ms//1000,'ChangedTimestamp')
                chats.add(chat)
                verified.add(mid)
                pending.pop(mid,None)
            elif ms>=cutoff or mid in pending:
                pending[mid] = ms
                missing.append(mid)
        require(len(chats)<=1,'ThreadConflict')
        if missing and chats:
            chat = chats.pop()
            work.append(dict(chat=chat,peer=state['chats'][chat]['peer'],
                             entries=entries,missing=missing))
    require(verified,'HistoryUnavailable')
    state['pending'] = pending
    return work, len(active), len(verified)


def align(state, job, visible):
    """Require one contiguous suffix, including an exact prior message as anchor."""
    rows = job['entries']
    known = state['known']
    start = first_anchor(job)
    if start<0:
        return []
    segment = rows[start:]
    if len(visible)<len(segment) or len(set(ms for _,ms in segment))!=len(segment):
        return []
    peer = job['peer']
    events = []
    for (mid,ms),item in zip(segment,visible[-len(segment):],strict=True):
        stamp = datetime.fromtimestamp(ms/1000,NZ).strftime('%H:%M')
        author,text = item['author'],item['text']
        mine = author=='You'
        if (item['clock']!=stamp or not text.strip() or
                not (mine or author in (peer,peer.split()[0]))):
            return []
        if mid in known:
            chat,_,direction,signature = known[mid]
            if chat!=job['chat'] or direction!=mine or signature!=digest(text):
                return []
        else:
            events.append(event(state,job['chat'],mid,ms,mine,text))
    if len(events)!=len(job['missing']):
        return []
    return events


def unplaced(state, snapshot):
    """Threads holding pending messages and none from an enrolled chat."""
    groups = [sorted(g,key=lambda x:x[1]) for g in snapshot['groups']]
    return [g for g in groups if any(mid in state['pending'] for mid,_ in g)
            and not any(mid in state['known'] for mid,_ in g)]


def process(state, request, now, client):
    work, recent, matched = plan(state,request['snapshot'],now)
    unknown = unplaced(state,request['snapshot'])
    if request['kind']=='plan':
        return dict(unknown=max(map(len,unknown),default=0),peers=[c['peer'] for c in state['chats'].values()],
                    jobs=[dict(chat=j['chat'],peer=j['peer'],need=len(j['entries'])-first_anchor(j))
                          for j in work])
    require(request['kind']=='finish','Protocol')
    captures = request['captures']
    rows = []
    reasons = set()
    if request.get('found'):
        save_private(ROOT/'messenger-unknown.json',dict(groups=unknown,found=request['found']))
    for job in work:
        capture = captures.get(job['chat'],{})
        if capture.get('state')!='Captured':
            reasons.add('ChatUnavailable')
            continue
        aligned = align(state,job,capture['messages'])
        if not aligned:
            reasons.add('UnverifiedSequence')
        rows.extend(aligned)
    added = deliver(client,state,rows) if rows else 0
    for row in rows:
        mid = row['message_id']
        stamp = state['pending'].pop(mid)
        state['known'][mid] = [row['chat_id'],stamp,row['from_me'],
                               digest(row['body']) if row.get('body') else None]
    if state['pending'] and not reasons:
        reasons.add('UnmappedHistory')
    state['through'] = now
    save_private(STATE,state)
    return dict(recent=recent,verified=matched,added=added,pending=len(state['pending']),
                left_read=request.get('leftRead',0),
                error=','.join(sorted(reasons)) or None)


def replay(state, request, now):
    """Hold out one acknowledged message without persisting or uploading."""
    snapshot = request['snapshot']
    plan(state,snapshot,now)
    known = state['known']
    candidates = []
    for group in snapshot['groups']:
        rows = sorted(group,key=lambda x:x[1])
        if len(rows)<2:
            continue
        (prior,_),(mid,ms) = rows[-2:]
        if (mid in known and prior in known and known[mid][2]==(request.get('audit')!='incoming')
                and known[mid][3] and known[prior][3]):
            candidates.append((ms,mid,rows))
    require(candidates,'NoReplayCandidate')
    ms,mid,rows = max(candidates)
    chat,_,direction,signature = known.pop(mid)
    job = dict(chat=chat,peer=state['chats'][chat]['peer'],entries=rows,missing=[mid])
    if request['kind']=='plan':
        return dict(jobs=[dict(chat=chat,peer=job['peer'],need=len(rows)-first_anchor(job))])
    capture = request['captures'].get(chat,{})
    if capture.get('state')!='Captured':
        return dict(error=capture.get('state','ChatUnavailable'))
    visible = capture['messages']
    events = align(state,job,visible)
    matched = len(events)==1 and events[0]['message_id']==mid and events[0]['from_me']==direction and (
        digest(events[0].get('body',''))==signature)
    report = dict(matched=matched,visible=len(visible),error=None if matched else 'ReplayMismatch')
    if not matched:
        for key,(ident,stamp) in zip(('anchor','latest'),rows[-2:]):
            sig=signature if ident==mid else known[ident][3]
            clock=datetime.fromtimestamp(stamp/1000,NZ).strftime('%H:%M')
            report[key]=dict(text=[i for i,r in enumerate(visible) if digest(r['text'])==sig],
                             time=[i for i,r in enumerate(visible) if r['clock']==clock],
                             author=[i for i,r in enumerate(visible) if r['author'] in (job['peer'],job['peer'].split()[0])])
    return report


def handle(request):
    now = datetime.now(UTC)
    start = now.isoformat()
    with httpx.Client(timeout=35,trust_env=False) as client:
        try:
            if request.get('kind')=='failure':
                reason = request.get('reason')
                require(False,reason if reason in ('SignIn','RestorePrompt','InboxUnavailable',
                    'Timeout','IndexUnavailable','WrongPage') else 'BrowserFailure')
            state = json.loads(private_text(STATE))
            require(state['owner']==(ROOT/'facebook-owner').read_text().strip(),'AccountMismatch')
            if request.get('audit'):
                return replay(state,request,int(now.timestamp()*1000))
            result = process(state,request,int(now.timestamp()*1000),client)
            if 'jobs' in result:
                return result
        except Exception as exc:
            reason = str(exc) if type(exc) is ValueError and re.fullmatch('[A-Za-z]{1,40}',str(exc)) else type(exc).__name__
            result = dict(error=reason,failed=True)
        if request.get('audit'):
            return result
        save_private(STATUS,dict(at=start,**result))
        Writer(client).send('facebook','Messenger','scan',
            [start,datetime.now(UTC).isoformat(),result.get('recent',0),result['error']])
        return result


def receive():
    size,=struct.unpack('=I',sys.stdin.buffer.read(4))
    require(0<size<=16000000,'MessageSize')
    return json.loads(sys.stdin.buffer.read(size))


def reply(message):
    data = json.dumps(message).encode()
    sys.__stdout__.buffer.write(struct.pack('=I',len(data))+data)
    sys.__stdout__.buffer.flush()


def main():
    os.umask(0o077)
    if sys.argv[1:]==['--install']:
        install()
        return
    if sys.argv[1:]!=[origin()]:
        raise SystemExit(1)
    request = receive()
    if request.get('kind')=='claude':
        from claude_chrome import run
        # Chrome owns stdout. Anything printed there would corrupt the protocol.
        with (ROOT/'claude.log').open('a') as log, redirect_stdout(log):
            run(lambda job: reply(job) or receive())
        reply(dict(step='done'))
        return
    reply(handle(request))


if __name__=='__main__':
    main()
