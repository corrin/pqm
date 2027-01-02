"""Messenger archive enrollment and native message delivery for ordinary Chrome."""
import hashlib
import json
import re
import sys
from datetime import UTC, datetime
from itertools import batched
from pathlib import Path
from zipfile import ZipFile

import httpx

from activity import send
from collector import ROOT, START
from facebook_archive import compare
from pqm_runtime import config, private_text, save_private
from source_text import wording

STATE = ROOT/'messenger-sync.json'
START_MS = int(START.timestamp()*1000)


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def digest(text):
    return hashlib.sha256(' '.join(text.split()).encode()).hexdigest()


def event(state, chat, mid, ms, mine, text, author=None):
    require(isinstance(mid,str) and mid.isdigit() and len(mid)<=32, 'InvalidMessageId')
    require(type(ms) is int and ms >= START_MS, 'InvalidTime')
    info = state['chats'][chat]
    return row(state,chat,info,mid,ms,None if mine else author or info['peer'],text)


def row(state, chat, info, mid, ms, author, text):
    """An enrolled chat ID is the other person's account ID. One found in the inbox is not."""
    owner = state['owner']
    return dict(app='facebook',account_id=owner,chat_id=chat,message_id=mid,
                at=datetime.fromtimestamp(ms/1000,UTC).isoformat(),from_me=author is None,
                is_group=bool(info.get('group')),chat=info['peer'],
                person_id=owner if author is None else None if 'path' in info else chat,
                person=state['name'] if author is None else author if info.get('group') else info['peer'],
                chars=len(text),**wording(text))


def prepare(path, references, owner):
    stats = compare(path, [dict(r,h=None,n=0) for r in references])
    require('failed_threads' in stats and not any(stats.get(k) for k in
            ('failed_threads','decode_failures','invalid_time','duplicate_id_seconds','other_json'))
            and stats.get('with_id') == stats['messages'], 'IncompleteArchive')
    require(owner.isdigit() and references and all(r['account_id']==owner for r in references),
            'AccountMismatch')
    refs = {r['message_id']:r for r in references}
    require(len(refs)==len(references),'AmbiguousReferences')
    with ZipFile(path) as archive:
        groups = [json.loads(archive.read(f)) for f in archive.namelist()
                  if f.lower().endswith('.json') and f!='export_report.json']
    messages = [msg for group in groups for msg in group['messages']]
    require(len({msg['messageId'] for msg in messages})==len(messages),'DuplicateMessageId')
    mine = {msg['senderName'] for msg in messages if refs.get(msg['messageId'],{}).get('from_me')}
    require(len(mine)==1 and stats.get('id_and_second',0)>=2,'OwnerUnverified')
    name = mine.pop()
    state = dict(owner=owner,name=name,chats={},known={},pending={})
    additions = []
    for group in groups:
        eligible = [m for m in group['messages'] if m['timestamp']>=START_MS]
        if not eligible:
            continue
        participants = group['participants']
        require(len(participants)==2 and participants.count(name)==1,'UnsupportedParticipants')
        peer = next(x for x in participants if x!=name)
        matches = {refs[m['messageId']]['chat_id'] for m in eligible if m['messageId'] in refs}
        require(len(matches)==1,'UnverifiedChat')
        chat = matches.pop()
        require(chat and chat!=owner and chat not in state['chats'] and peer,'AmbiguousChat')
        state['chats'][chat] = dict(peer=peer)
        for msg in eligible:
            mid,ms = msg['messageId'],msg['timestamp']
            require(msg['senderName'] in participants,'UnknownAuthor')
            outgoing = msg['senderName']==name
            text = '' if msg.get('isUnsent') else msg.get('text') or ''
            if mid in refs:
                ref = refs[mid]
                require(int(ref['sec'])==ms//1000 and ref['from_me']==outgoing and
                        ref['person_id']==(owner if outgoing else chat),'ReferenceConflict')
            else:
                additions.append(event(state,chat,mid,ms,outgoing,text))
            state['known'][mid] = [chat,ms,outgoing,digest(text)]
    for mid,r in refs.items():
        if r['chat_id'] in state['chats']:
            state['known'].setdefault(mid,[r['chat_id'],int(r['sec'])*1000,r['from_me'],None])
    return state, additions


def deliver(client, state, rows):
    cfg = config()
    count = sum(send(client,cfg,'messages',list(batch)) for batch in batched(rows,500))
    names = {state['owner']:state['name'],**{k:v['peer'] for k,v in state['chats'].items()}}
    labels = [dict(account_id=state['owner'],user_id=k,name=v) for k,v in names.items()]
    for batch in batched(labels,100):
        send(client,cfg,'facebook_names',list(batch))
    return count


def enroll(path, references, apply=False):
    state, rows = prepare(path,references,(ROOT/'facebook-owner').read_text().strip())
    result = dict(chats=len(state['chats']),eligible=len(state['known']),new=len(rows),
                  withheld=sum('withheld' in r for r in rows))
    if apply:
        require(not STATE.exists(),'AlreadyEnrolled')
        with httpx.Client(timeout=45,trust_env=False) as client:
            result['added'] = deliver(client,state,rows)
        save_private(STATE,state)
    return result


if __name__=='__main__':
    if len(sys.argv)!=3 or sys.argv[1] not in ('--preview','--enroll'):
        raise SystemExit('Expected --preview or --enroll and a Messenger ZIP')
    print(json.dumps(enroll(Path(sys.argv[2]),json.load(sys.stdin),sys.argv[1]=='--enroll')))
