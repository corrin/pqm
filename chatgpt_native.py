"""Chrome native host for the enrolled ChatGPT account."""
from collections import defaultdict
from datetime import datetime, UTC, timedelta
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
from urllib.parse import urlsplit
from collector import (ROOT, START, Writer, check_owner, chrome_root, conversation,
                       micros, neon_row, read, snapshot)
from pqm_runtime import chrome_log, log_chrome_failure, log_failure, save_private
from source_text import wording, reply_wording

ORIGIN = 'chrome-extension://llfkljhhoidainkcagfljfjcghefhmjm/'
HOST = 'nz.pqm.chatgpt'
NZ = ZoneInfo('Pacific/Auckland')
ID = re.compile(r'[A-Za-z0-9_-]{1,128}')


def install():
    target = Path.home()/('Library/Application Support/Google/Chrome' if sys.platform=='darwin'
                          else '.config/google-chrome')/'NativeMessagingHosts'
    target.mkdir(exist_ok=True, parents=True)
    entry = Path(sys.executable)
    if not getattr(sys,'frozen',False):
        entry = ROOT/'chatgpt-native-host'
        command = shlex.join([sys.executable,str(Path(__file__).resolve())])
        entry.write_text(f'#!/bin/sh\nexec {command} "$@"\n',encoding="utf8")
        entry.chmod(0o700)
    (target/(HOST+'.json')).write_text(json.dumps(dict(name=HOST,description='PQM ChatGPT',
        path=str(entry),type='stdio',allowed_origins=[ORIGIN])))


def known_chats(provider, site):
    path = chrome_root()/'Default'/'History'
    check_owner(path,read(ROOT/'collector.json')['profiles']['Default'])
    rows = snapshot(path, """select distinct u.url from visits v join urls u on u.id=v.url
                    where v.visit_time>=? and v.originator_cache_guid!=''
                    and u.url like ?""",(micros(START),f'https://{site}/%'))
    return {c[1] for url, in rows if (c:=conversation(urlsplit(url))) and c[0]==provider}


def stamp(value):
    if isinstance(value,str):
        at = datetime.fromisoformat(value)
        if at.tzinfo is None:
            raise ValueError('Timestamp')
        return at
    if not isinstance(value,(int,float)) or isinstance(value,bool):
        raise ValueError('Timestamp')
    return datetime.fromtimestamp(value,UTC)


def turns(chat, project, end, default='ChatGPT'):
    title = wording(chat.get('title')).get('body','').strip()[:240] or default
    active = None
    seen = set()
    result = []
    for m in chat['messages']:
        if m['role']=='user':
            active = None
        text = m['text']
        if not text.strip() or m.get('automated'):
            continue
        if m['role']=='user':
            if text.startswith('Collect my user turns for ') and 'submit_chat_review' in text:
                continue
            at = stamp(m['at'])
            if not START <= at < end:
                continue
            if not ID.fullmatch(m['id']) or m['id'] in seen:
                raise ValueError('MessageID')
            seen.add(m['id'])
            clean = wording(text)
            if 'withheld' in clean:
                clean = dict(withheld='possible_credential')
            active = dict(source_id=chat['id'],message_id=m['id'],sent_at=at.isoformat(),
                          topic=title,basis='conversation',**clean)
            if project:
                active['project_id'] = project
            result.append((at.astimezone(NZ).date().isoformat(),active))
        elif active and m['role']=='assistant' and 'body' in active:
            body = reply_wording(text).get('body')
            if body and m.get('at') and ID.fullmatch(m['id']) and stamp(m['at'])>=at:
                active.update(reply_body=body,reply_at=stamp(m['at']).isoformat(),reply_id=m['id'])
            active = None
    return result


class Sync:
    provider = 'chatgpt'
    title = 'ChatGPT'
    site = 'chatgpt.com'
    source = 'chatgpt-web'
    label = 'ChatGPT in Chrome'
    # A chat's update time can trail its newest message.
    recheck = timedelta(hours=2)

    def __init__(self,writer,root=ROOT):
        self.writer = writer
        self.path = root/(self.provider+'-sync.json')
        self.status = root/(self.provider+'-status.json')
        self.preview = (root/(self.provider+'-preview')).exists()
        self.end = datetime.now(UTC)
        self.pending = {}
        self.count = 0
        self.skipped = {}
        self.started = False
        self.done = False
        self.days = defaultdict(list)

    def start(self,user,chats):
        if self.started or not user or not chats:
            raise ValueError('EmptyInventory')
        owner = sha256(user.encode()).hexdigest()
        state = read(self.path) if self.path.exists() else {}
        items = {c['id']:c for c in chats}
        if state and owner!=state['owner']:
            raise PermissionError('WrongAccount')
        if not state and len(known_chats(self.provider,self.site).intersection(items))<2:
            raise PermissionError('AccountUnverified')
        self.state = dict(owner=owner, versions=state.get('versions',{}))
        self.started = True
        self.total = len(items)
        recent = (self.end-self.recheck).timestamp()*1000
        for key,c in items.items():
            if not ID.fullmatch(key) or not isinstance(c['updated'],int):
                raise ValueError('Index')
            if c['updated'] < START.timestamp()*1000:
                continue
            if c['updated']>=recent or self.state['versions'].get(key)!=[c['updated'],c['project']]:
                self.pending[key]=c
        self.changed = len(self.pending)
        self.report('reading')
        return sorted(self.pending,key=lambda k:self.pending[k]['updated'],reverse=True)

    def report(self,state):
        save_private(self.status,dict(at=self.end.isoformat(),state=state,
            listed=getattr(self,'total',0),selected=getattr(self,'changed',0),
            remaining=len(self.pending),turns=self.count,skipped=self.skipped))

    def accept(self,chat):
        meta = self.pending[chat['id']]
        project = meta.get('project') or chat.get('project')
        if project and not ID.fullmatch(project):
            raise ValueError('Project')
        for day,turn in turns(chat,project,self.end,self.title):
            self.days[day].append(turn)
            self.count+=1
        self.state['versions'][chat['id']]=[meta['updated'],meta['project']]
        del self.pending[chat['id']]
        self.report('reading')

    def skip(self,chat,reason):
        del self.pending[chat]
        self.skipped[chat]=reason if re.fullmatch('[A-Za-z0-9]{1,42}',reason) else 'RequestFailed'

    def finish(self,error=None):
        if self.done:
            raise ValueError('Finished')
        if not error:
            if not self.started or self.pending:
                raise ValueError('Incomplete')
            if self.preview:
                self.report('preview')
                self.done=True
                return
        if not self.preview:
            if self.started:
                # Chats read before a failure are kept, so the next run carries on from there.
                self.upload()
            self.writer.send(self.source,self.label,'scan',
                             [START.isoformat(),self.end.isoformat(),self.count if not error else 0,
                              error or ('ChatsUnreadable' if self.skipped else None)])
        self.report(error or 'uploaded')
        self.done=True

    def upload(self):
        for day,items in sorted(self.days.items()):
            items.sort(key=lambda i:(i['sent_at'],i['message_id']))
            receipt = neon_row(self.writer.client,self.writer.key,
                'select collector.chat_batch($1,$2::date,$3::jsonb) as n',
                [self.provider,day,json.dumps(items,allow_nan=False)])
            if int(receipt['n'])!=len(items):
                raise RuntimeError('IncompleteReceipt')
        save_private(self.path,self.state)

    def handle(self,msg):
        kind=msg['kind']
        if kind in ('error','skip'):
            log_chrome_failure(self.source,msg)
        if kind=='window':
            if self.path.exists() and sha256(msg['user'].encode()).hexdigest()!=read(self.path)['owner']:
                raise PermissionError('WrongAccount')
            return dict(ok=True,since=int(START.timestamp()*1000))
        if kind=='progress' and not self.started and msg['stage'] in ('active','archives','projects'):
            self.total=int(msg['count'])
            self.report(msg['stage'])
            return dict(ok=True)
        if kind=='start':
            return dict(ok=True,todo=self.start(msg['user'],msg['chats']))
        if kind=='chat':
            self.accept(msg['chat'])
        elif kind=='skip':
            self.skip(msg['id'],msg['reason'])
        elif kind=='finish':
            self.finish()
        elif kind=='error':
            reason=msg.get('reason','')
            self.finish(reason if re.fullmatch('[A-Za-z0-9]{1,42}',reason) else 'RequestFailed')
        else:
            raise ValueError('Protocol')
        return dict(ok=True)


def serve(sync):
    reason='Disconnected'
    try:
        while not sync.done:
            header=sys.stdin.buffer.read(4)
            if not header:
                break
            size,=struct.unpack('=I',header)
            if size>16_000_000:
                raise ValueError('MessageSize')
            try:
                response=sync.handle(json.loads(sys.stdin.buffer.read(size)))
            except Exception as exc:
                reason=log_failure(sync.source,exc)
                response=dict(ok=False,reason=reason)
            data=json.dumps(response).encode()
            sys.stdout.buffer.write(struct.pack('=I',len(data))+data)
            sys.stdout.buffer.flush()
            if not response['ok']:
                break
    finally:
        if not sync.done:
            sync.finish(reason)


def main():
    os.umask(0o077)
    if sys.argv[1:]==['--install']:
        install()
        return
    if sys.argv[1:]!=[ORIGIN]:
        raise SystemExit(1)
    chrome_log()
    with httpx.Client(timeout=60,trust_env=False) as client:
        serve(Sync(Writer(client)))


if __name__=='__main__':
    main()
