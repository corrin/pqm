"""Resolve communication handles and write confirmed cards to Google Contacts."""
import sqlite3
import json
import re
from datetime import UTC, datetime, timedelta
from collections import defaultdict
from contextlib import closing
from pathlib import Path
from google_people import canonical, connect, identity

from activity import send
from pqm_runtime import ROOT, private_text, save_private

LIB = Path.home()/"Library"


def enrollment():
    settings = ROOT/'collector.json'
    return json.loads(private_text(settings)).get('google_contacts') if settings.exists() else None


def directory(cards):
    matches = defaultdict(set)
    for row in cards:
        name = (row['first']+' '+row['last']).strip()
        for kind, key in identity(row):
            if kind=='address':
                matches[key].add((row['resource'], name))
    return {k:next(iter(v)) for k,v in matches.items() if len(v)==1 and all(next(iter(v)))}


def labels(cards):
    names = directory(cards)
    seen = set()
    for path, query in [
        ("Messages/chat.db","select id from handle union select chat_identifier from chat where style=45"),
        ("Application Support/CallHistoryDB/CallHistory.storedata","select distinct ZADDRESS from ZCALLRECORD")]:
        with closing(sqlite3.connect((LIB/path).as_uri()+"?mode=ro",uri=True)) as db:
            for address, in db.execute(query):
                if not address or address in seen:
                    continue
                seen.add(address)
                match = names.get(canonical(address))
                if match:
                    yield {"handle":address,"contact_id":match[0],"name":match[1]}


def upload(client, config):
    source = enrollment()
    if not source:
        raise ValueError('GoogleAccountRequired')
    with connect(source['account']) as people:
        cards = people.list_cards()
        if source.get('collect_senders') is True:
            sync_senders(people, cards, datetime.now(UTC))
        rows = list(labels(cards))
    send(client,config,"names",rows)
    return len(rows)


def messenger_senders(state, start, end):
    received = {chat for chat, stamp, mine, _ in state['known'].values()
                if not mine and start.timestamp() <= stamp/1000 < end.timestamp()}
    for chat in sorted(received):
        parts = state['chats'][chat]['peer'].split()
        if len(parts) == 2 and re.fullmatch('[0-9]{7,20}', chat) and chat != state['owner']:
            yield dict(first=parts[0], last=parts[1],
                       urls=['https://www.facebook.com/profile.php?id='+chat])


def whatsapp_senders(path, start, end):
    from local_imports import whatsapp
    peers = {(row['person_id'],row['person']) for row in whatsapp(path,start,end)
             if not row['from_me'] and not row['is_group'] and row['person_id'] and row['person']}
    if not peers:
        return
    contacts = path.with_name('ContactsV2.sqlite')
    with closing(sqlite3.connect(contacts.as_uri()+'?mode=ro',uri=True)) as db:
        for jid, name in sorted(peers):
            if not re.fullmatch(r'[0-9]+@(?:lid|s\.whatsapp\.net)', jid):
                continue
            rows = db.execute("""
                select ZGIVENNAME,ZLASTNAME,ZPHONENUMBER,ZWHATSAPPID
                from ZWAADDRESSBOOKCONTACT where ZLID in (?,?) or ZWHATSAPPID=?
            """,(jid,jid.split('@')[0] if jid.endswith('@lid') else jid,jid)).fetchall()
            if len(rows) != 1:
                continue
            first,last,number,account = rows[0]
            if not all((first,last,number,account)) or f'{first} {last}' != name:
                continue
            if re.fullmatch(r'[0-9]+@s\.whatsapp\.net',account) and canonical(number)=='+'+account.split('@')[0]:
                yield dict(first=first,last=last,phones=[number])


def sender_batch(cards):
    # A shared number or duplicate display name must not let input order pick a winner.
    by_key = defaultdict(set)
    unique = {}
    for card in cards:
        key = json.dumps(card,sort_keys=True)
        unique[key] = card
        for item in identity(card) | {('name',card['first'].casefold(),card['last'].casefold())}:
            by_key[item].add(key)
    blocked = {key for group in by_key.values() if len(group)>1 for key in group}
    return [card for key,card in unique.items() if key not in blocked], len(blocked)


def sync_senders(people, existing, now):
    from local_imports import WHATSAPP
    from collector import START
    checkpoint = ROOT/'google-senders-status.json'
    state = json.loads(private_text(checkpoint)) if checkpoint.exists() else {}
    previous = datetime.fromisoformat(state['checked']) if state else START
    start = max(START, min(previous,now)-timedelta(hours=48))
    incoming = []
    messenger = ROOT/'messenger-sync.json'
    if messenger.exists():
        snapshot = json.loads(private_text(messenger))
        if snapshot['owner'] != (ROOT/'facebook-owner').read_text().strip():
            raise ValueError('AccountMismatch')
        incoming.extend(messenger_senders(snapshot,start,now))
    if WHATSAPP.is_file():
        incoming.extend(whatsapp_senders(WHATSAPP,start,now))
    cards, blocked = sender_batch(incoming)
    added = 0
    for card in cards:
        try:
            pending = plan_cards(existing, [card])
        except ValueError as exc:
            if str(exc) not in ('AmbiguousContact','ContactNeedsReview'):
                raise
            blocked += 1
            continue
        if pending:
            existing.append(people.write(card))
            added += 1
    save_private(checkpoint,dict(checked=now.isoformat(), candidates=len(cards), review=blocked, added=added))


def plan_cards(cards, incoming):
    def name(row):
        return ' '.join((row['first']+' '+row['last']).casefold().split())

    rows = list(cards)
    actions = []
    for card in sorted(incoming, key=lambda c: (name(c), sorted(identity(c)))):
        ids = identity(card)
        if not ids or not name(card):
            raise ValueError('MissingContactIdentity')
        matches = [r for r in rows if ids & identity(r)]
        named = [r for r in rows if name(r) == name(card)]
        if len(matches) > 1 or any(r not in matches for r in named):
            raise ValueError('AmbiguousContact')
        if matches:
            if name(matches[0]) != name(card) or not ids <= identity(matches[0]):
                raise ValueError('ContactNeedsReview')
            continue
        actions.append(card)
        rows.append(card)
    return actions


def google_contacts(mode):
    source = enrollment()
    if not source or not source.get('account'):
        raise ValueError('GoogleAccountRequired')
    account = source['account']
    with connect(account, authorize=mode=='--contacts-authorize') as people:
        if mode=='--contacts-authorize':
            return 0
        existing = people.list_cards()
        batch = json.loads(private_text(ROOT/'google-contacts-import.json'))
        if batch['account'] != account:
            raise ValueError('WrongAccount')
        cards, blocked = sender_batch(batch['cards'])
        if blocked:
            raise ValueError('AmbiguousContact')
        pending = []
        for row in cards:
            if 'resource' not in row:
                pending.extend(plan_cards(existing,[row]))
                continue
            targets = [c for c in existing if c['resource']==row['resource']]
            ids = identity(row)
            if len(targets)!=1 or not ids or any(targets[0][k]!=row[k] for k in ('first','last')):
                raise ValueError('ContactChanged')
            if any(ids & identity(c) for c in existing if c!=targets[0]):
                raise ValueError('AmbiguousContact')
            if not ids <= identity(targets[0]):
                pending.append(row)
        preview = mode=='--contacts-preview'
        if not preview:
            for row in pending:
                people.write(row)
        save_private(ROOT/'google-contacts-status.json',
                     dict(state='Preview' if preview else 'Verified',pending=len(pending) if preview else 0,
                          written=0 if preview else len(pending),google_cards=len(existing)+
                          (0 if preview else sum('resource' not in row for row in pending))))
        return 0
