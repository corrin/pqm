"""Find Messenger chats that are not enrolled and place their messages."""
from collections import Counter
from datetime import datetime, timedelta
from hashlib import sha256
import json
import re
from zoneinfo import ZoneInfo

from messenger_sync import START_MS, digest, event, row as message

NZ = ZoneInfo('Pacific/Auckland')
DAY = 86400000
# One run has five minutes, and a chat takes about fifteen seconds.
LIMIT = 12
WEEKDAYS = ('monday','tuesday','wednesday','thursday','friday','saturday','sunday')
AGE = re.compile(r'(\d+)\s*([mhdwy])')


def stamp(day, clock, now):
    """Minute shown beside a message, in milliseconds. Undecryptable rows show 1970."""
    day = day.strip().rstrip(',').lower()
    today = datetime.fromtimestamp(now/1000,NZ).replace(hour=0,minute=0,second=0,microsecond=0)
    if day in WEEKDAYS:
        today -= timedelta(days=(today.weekday()-WEEKDAYS.index(day)-1)%7+1)
    elif day == 'yesterday':
        today -= timedelta(days=1)
    elif day not in ('','today','at'):
        try:
            today = datetime.strptime(day,'%d %B %Y').replace(tzinfo=NZ)
        except ValueError:
            return None
    hour,minute = map(int,clock.split(':'))
    return int(today.replace(hour=hour,minute=minute).timestamp()*1000) if today.year > 1970 else None


def words(lines):
    """Row text without its unread marker, separator and age."""
    lines = [re.sub(r'^unread( messages?)?:?\s*','',t,flags=re.I) for t in lines]
    return [t for t in lines if t and t != '·' and not AGE.fullmatch(t)]


def title(lines):
    return next(iter(words(lines)),'')


def preview(lines):
    return digest(' '.join(words(lines)))


def age(lines):
    """Shortest and longest age in milliseconds that the row's rounded age can mean."""
    match = next((m for t in reversed(lines) if (m := AGE.fullmatch(t))),None)
    unit = dict(m=60000,h=3600000,d=DAY,w=7*DAY,y=365*DAY)[match[2]] if match else 0
    return (int(match[1])*unit,(int(match[1])+1)*unit) if match else (0,float('inf'))


def unplaced(state, snapshot):
    """Indexed threads holding pending messages and none from a known chat."""
    groups = [sorted(g,key=lambda x:x[1]) for g in snapshot['groups']]
    return [g for g in groups if any(mid in state['pending'] for mid,_ in g)
            and not any(mid in state['known'] for mid,_ in g)]


def choose(state, snapshot, chats, now):
    """Open only chats that can hold something new."""
    groups = unplaced(state,snapshot)
    ids = waiting(state,groups)
    paths = {c.get('path') for c in state['chats'].values()}
    peers = {c['peer'] for c in state['chats'].values() if 'path' not in c}
    oldest = min((ms for g in groups for mid,ms in g if mid in state['pending']),default=now)
    private, pages = [], []
    for chat in chats:
        path, lines = chat['path'], chat['lines']
        shortest, longest = age(lines)
        if path.startswith('/e2ee/'):
            # The index lists every encrypted message, so only its unplaced threads matter.
            if (ids and ids != state.get('tried') and path not in paths
                    and title(lines) not in peers and shortest <= now-oldest):
                private.append(dict(path=path,need=max(map(len,groups))))
            continue
        seen, last = state.get('pages',{}).get(path,(None,START_MS))
        if shortest <= now-START_MS and (seen != preview(lines) or now-longest > last):
            pages.append(dict(path=path,need=30))
    return (private+pages)[:LIMIT]


def waiting(state, groups):
    return sorted(mid for g in groups for mid,_ in g if mid in state['pending'])


def discover(state, request, now):
    rows = {c['path']:c['lines'] for c in request.get('chats') or ()}
    groups = unplaced(state,request['snapshot'])
    seen = {}
    events = []
    for chat in request.get('found') or ():
        if chat.get('state') != 'Captured' or chat['path'] not in rows:
            continue
        path, name = chat['path'], title(rows[chat['path']])
        items = [dict(m,ms=ms) for m in chat['messages'] if (ms := stamp(m['day'],m['clock'],now)) is not None]
        if not items or not name:
            continue
        others = {m['author'] for m in items}-{'You'}
        info = dict(peer=name,path=path,group=bool(others-{name,name.split()[0]}))
        if path.startswith('/e2ee/'):
            seen[path] = info, items
        else:
            pages = state.setdefault('pages',{})
            since = max(START_MS,pages[path][1]-DAY) if path in pages else START_MS
            events.extend(page_events(state,path,info,items,since))
            pages[path] = [preview(rows[path]),items[-1]['ms']]
    missed = any(c['path'].startswith('/e2ee/') and c['path'] not in seen for c in request.get('found') or ())
    if seen and not missed:
        state['tried'] = waiting(state,groups)
    matches = [(i,path) for i,g in enumerate(groups) for path,(_,items) in seen.items() if same(g,items)]
    for i,path in matches:
        # Every minute must agree, in order, for one thread and one chat only.
        if sum(a == i for a,_ in matches) != 1 or sum(b == path for _,b in matches) != 1:
            continue
        info, items = seen[path]
        # One matching minute is weak evidence while another candidate is unread.
        if missed and min(len(groups[i]),len(items)) < 2:
            continue
        chat = path.rsplit('/',1)[1]
        if chat in state['chats']:
            continue
        state['chats'][chat] = info
        n = min(len(groups[i]),len(items))
        for (mid,ms),item in zip(groups[i][-n:],items[-n:],strict=True):
            mine = item['author'] == 'You'
            if mid in state['pending']:
                events.append(event(state,chat,mid,ms,mine,item['text'],None if mine else item['author']))
            else:
                state['known'][mid] = [chat,ms,mine,digest(item['text'])]
    return events


def same(group, items):
    n = min(len(group),len(items))
    return [ms//60000 for _,ms in group[-n:]] == [m['ms']//60000 for m in items[-n:]]


def page_events(state, path, info, items, since):
    """Unencrypted chats are not indexed, so the message itself supplies a repeatable ID."""
    chat = path.rsplit('/',1)[1]
    repeats = Counter()
    for item in items:
        if item['ms'] < since:
            continue
        key = (path,item['ms'],item['author'],item['text'])
        repeats[key] += 1
        mid = 'page-'+sha256(json.dumps([*key,repeats[key]]).encode()).hexdigest()[:32]
        yield message(state,chat,info,mid,item['ms'],None if item['author'] == 'You' else item['author'],item['text'])
