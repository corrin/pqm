"""Resolve communication handles and write confirmed cards to Google Contacts."""
import sqlite3
import json
import re
import subprocess
from datetime import UTC, datetime, timedelta
from collections import defaultdict
from contextlib import closing
from pathlib import Path
from urllib.parse import unquote

from activity import send
from pqm_runtime import ROOT, private_text, save_private

LIB = Path.home()/"Library"


def canonical(value):
    value = value.strip().casefold()
    if "@" in value:
        return value
    number = "".join(c for c in value if c not in " ()-.")
    if number.startswith("0") and not number.startswith("00"):
        number = "+64"+number[1:]
    if number.startswith("+") and number[1:].isdecimal() and len(number)>8:
        return number
    return None


def google_book(books, account, container):
    prefix = container.split(':')[0].casefold()
    candidates = [path for path in books if path.parent.name.casefold() == prefix]
    if len(candidates) != 1:
        raise ValueError("GoogleContainerUnavailable")
    path = candidates[0]
    with closing(sqlite3.connect(path.as_uri()+"?mode=ro",uri=True)) as db:
        paths = [unquote(value).casefold().split('/') for value, in db.execute(
            "select distinct zexternalcollectionpath from zabcdrecord where zexternalcollectionpath is not null")]
    if not paths or not account or any(account.casefold() not in parts for parts in paths):
        raise ValueError("GoogleAccountUnverified")
    return path


def enrollment():
    settings = ROOT/'collector.json'
    return json.loads(private_text(settings)).get('google_contacts') if settings.exists() else None


def directory():
    matches = defaultdict(set)
    books = list((LIB/"Application Support/AddressBook").rglob("AddressBook*.abcddb"))
    if not books:
        raise FileNotFoundError("Address book unavailable")
    source = enrollment()
    if source is not None:
        books = [google_book(books, source['account'], source['container'])]
    for path in books:
        with closing(sqlite3.connect(path.as_uri()+"?mode=ro",uri=True)) as db:
            for table, field in (("ZABCDPHONENUMBER","ZFULLNUMBER"),("ZABCDEMAILADDRESS","ZADDRESS")):
                for address, uid, first, last in db.execute(f"""
                    select a.{field},r.ZUNIQUEID,r.ZFIRSTNAME,r.ZLASTNAME
                    from {table} a join ZABCDRECORD r on r.Z_PK=a.ZOWNER
                    where a.{field} is not null"""):
                    key = canonical(address)
                    name = " ".join(filter(None,(first,last))).strip()
                    if key:
                        matches[key].add((uid,name))
    return {k:next(iter(v)) for k,v in matches.items() if len(v)==1 and all(next(iter(v)))}


def labels():
    names = directory()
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
    if source and source.get('collect_senders') is True:
        sync_senders(source, datetime.now(UTC))
    rows = list(labels())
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


def sync_senders(source, now):
    from local_imports import WHATSAPP
    from collector import START
    checkpoint = ROOT/'google-senders-status.json'
    state = json.loads(private_text(checkpoint)) if checkpoint.exists() else {}
    previous = datetime.fromisoformat(state['checked']) if state else START
    start = max(START, min(previous,now)-timedelta(hours=48))
    books = (LIB/'Application Support/AddressBook').rglob('AddressBook*.abcddb')
    path = google_book(books,source['account'],source['container'])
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
    with closing(sqlite3.connect(path.as_uri()+'?mode=ro',uri=True)) as db:
        names = {' '.join(filter(None,row)).strip().casefold() for row in db.execute(
            'select ZFIRSTNAME,ZLASTNAME from ZABCDRECORD')}
        urls = {v.rstrip('/') for v, in db.execute('select ZURL from ZABCDURLADDRESS where ZURL is not null')}
        numbers = {canonical(v) for v, in db.execute('select ZFULLNUMBER from ZABCDPHONENUMBER where ZFULLNUMBER is not null')}
    pending = []
    for card in cards:
        if any(v in urls or v in numbers for _,v in identity(card)):
            continue
        if (card['first']+' '+card['last']).casefold() in names:
            blocked += 1
            continue
        pending.append(card)
    added = 0
    if pending:
        added = save_senders(source['container'],pending)
    save_private(checkpoint,dict(checked=now.isoformat(), candidates=len(cards), review=blocked, added=added))


def save_senders(container, cards):
    batch = ROOT/'google-contacts-import.json'
    report = ROOT/'google-contacts-status.json'
    if batch.exists():
        raise FileExistsError('ContactImportInProgress')
    prior = report.stat().st_mtime_ns if report.exists() else None
    save_private(batch,dict(google_container=container,cards=cards))
    try:
        subprocess.run(['/usr/bin/open','-g','-W',str(ROOT/'dist/PQM Collector.app'),
                        '--args','--contacts-sync'],check=True,timeout=90)
        result = json.loads(private_text(report))
        if report.stat().st_mtime_ns == prior or result['state'] not in ('SavedLocally','Checked'):
            raise RuntimeError('GoogleContactSaveFailed')
        return result['added']
    finally:
        batch.unlink(missing_ok=True)


def identity(row):
    keys = set()
    for field in ('phones', 'emails'):
        for item in row.get(field, []):
            value = canonical(item)
            if value:
                keys.add(('address', value))
    for url in row.get('urls', []):
        keys.add(('url', url.strip().rstrip('/')))
    for service, username in row.get('messaging', []):
        keys.add((service.casefold(), username.strip()))
    return keys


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
    import Contacts as cn
    import threading

    report = ROOT/'google-contacts-status.json'
    def status(**data):
        save_private(report, data)

    try:
        store = cn.CNContactStore.alloc().init()
        auth = lambda: cn.CNContactStore.authorizationStatusForEntityType_(cn.CNEntityTypeContacts)
        if mode == '--contacts-authorize' and auth() == cn.CNAuthorizationStatusNotDetermined:
            done = threading.Event()
            status(state='RequestingPermission')
            store.requestAccessForEntityType_completionHandler_(cn.CNEntityTypeContacts,
                lambda granted, error: done.set())
            if not done.wait(240):
                raise TimeoutError()
        if auth() != cn.CNAuthorizationStatusAuthorized:
            status(state='ContactsPermissionRequired', code=int(auth()))
            return 1
        books, error = store.containersMatchingPredicate_error_(None, None)
        if error:
            raise RuntimeError('ContainerReadFailed')
        targets = [c for c in books if c.name() == 'Google' and c.type() == cn.CNContainerTypeCardDAV]
        if len(targets) != 1:
            status(state='GoogleAccountUnverified', matches=len(targets))
            return 1
        target = targets[0].identifier()
        keys = [cn.CNContactGivenNameKey, cn.CNContactFamilyNameKey, cn.CNContactNicknameKey,
                cn.CNContactPhoneNumbersKey, cn.CNContactEmailAddressesKey,
                cn.CNContactUrlAddressesKey, cn.CNContactInstantMessageAddressesKey]
        def fetch():
            req = cn.CNContactFetchRequest.alloc().initWithKeysToFetch_(keys)
            req.setUnifyResults_(False)
            req.setPredicate_(cn.CNContact.predicateForContactsInContainerWithIdentifier_(target))
            rows = []
            def receive(c, stop):
                rows.append(dict(first=c.givenName(), last=c.familyName(), nickname=c.nickname(),
                    phones=[v.value().stringValue() for v in c.phoneNumbers()],
                    emails=[v.value() for v in c.emailAddresses()],
                    urls=[v.value() for v in c.urlAddresses()],
                    messaging=[(v.value().service(), v.value().username()) for v in c.instantMessageAddresses()]))
                return False
            ok, err = store.enumerateContactsWithFetchRequest_error_usingBlock_(req, None, receive)
            if not ok or err:
                raise RuntimeError('ContactReadFailed')
            return rows
        cards = fetch()
        if mode == '--contacts-authorize':
            status(state='Authorized', google_cards=len(cards), google_container=str(target),
                   default=target==store.defaultContainerIdentifier())
            return 0
        batch = json.loads(private_text(ROOT/'google-contacts-import.json'))
        if batch['google_container'] != target:
            raise ValueError('WrongContainer')
        pending = plan_cards(cards, batch['cards'])
        if mode == '--contacts-preview' or not pending:
            status(state='Preview' if mode=='--contacts-preview' else 'Checked',
                   pending=len(pending), added=0, google_cards=len(cards))
            return 0
        save = cn.CNSaveRequest.alloc().init()
        def labeled(value):
            return cn.CNLabeledValue.labeledValueWithLabel_value_(cn.CNLabelOther, value)
        for row in pending:
            c = cn.CNMutableContact.alloc().init()
            c.setGivenName_(row['first'])
            c.setFamilyName_(row['last'])
            c.setNickname_(row.get('nickname',''))
            c.setPhoneNumbers_([labeled(cn.CNPhoneNumber.phoneNumberWithStringValue_(s)) for s in row.get('phones',[])])
            c.setEmailAddresses_([labeled(s) for s in row.get('emails',[])])
            c.setUrlAddresses_([labeled(s) for s in row.get('urls',[])])
            c.setInstantMessageAddresses_([labeled(cn.CNInstantMessageAddress.alloc().initWithUsername_service_(s,service))
                                           for service,s in row.get('messaging',[])])
            save.addContact_toContainerWithIdentifier_(c,target)
        ok, error = store.executeSaveRequest_error_(save,None)
        if not ok or error:
            status(state='SaveFailed', code=error.code() if error else None)
            return 1
        after = fetch()
        if plan_cards(after,batch['cards']):
            raise RuntimeError('ReadBackFailed')
        status(state='SavedLocally', added=len(pending), google_cards=len(after))
        return 0
    except Exception as exc:
        status(state=type(exc).__name__, line=__import__('traceback').extract_tb(exc.__traceback__)[-1].lineno)
        return 1
