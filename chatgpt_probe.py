"""Read-only macOS probe. Count visible ChatGPT turns without storing chat content."""
import argparse
from datetime import date, datetime, time, timedelta
from hashlib import sha256
import json
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

from collector import check_owner, chrome_root, conversation, micros, read, ROOT, snapshot

NZ = ZoneInfo('Pacific/Auckland')


def chat_id(url):
    c = conversation(urlsplit(url))
    if c and c[0] == 'chatgpt':
        return c[1]


def candidates(day):
    path = chrome_root()/'Default'/'History'
    prefs = read(ROOT/'collector.json')
    check_owner(path, prefs['profiles']['Default'])
    bounds = tuple(micros(datetime.combine(d, time.min, NZ)) for d in (day,day+timedelta(days=1)))
    rows = snapshot(path, """select u.url from visits v join urls u on u.id=v.url
                    where v.visit_time>=? and v.visit_time<? and v.originator_cache_guid!=''
                    and u.url like 'https://chatgpt.com/%' order by v.visit_time""",bounds)
    # Never replay query parameters from history.
    return {chat_id(url):'https://chatgpt.com'+urlsplit(url).path for url, in rows if chat_id(url)}


def summary(events):
    users, replies = [], []
    current = None
    for role, text in events:
        if role=='AXHeading' and text in ('You said:', 'ChatGPT said:'):
            current = []
            (users if text=='You said:' else replies).append(current)
        elif role=='AXStaticText' and current is not None and text not in ('You said:', 'ChatGPT said:'):
            current.append(text)
        elif role=='AXButton' and text in ('Copy message','Edit message','Copy'):
            current = None
    # Digests compare the two reads in memory only.
    def digest(parts):
        return sha256(' '.join(' '.join(parts).split()).encode()).digest()
    return [[digest(parts) for parts in group if any(parts)] for group in (users,replies)]


def inspect(area, attr):
    links, events = {}, []
    stack = [area]
    for _ in range(10000):
        if not stack:
            return links, summary(events)
        node = stack.pop()
        role = attr(node,'AXRole')
        if role=='AXLink':
            url = str(attr(node,'AXURL') or '')
            key = chat_id(url)
            if key:
                links[key] = 'https://chatgpt.com'+urlsplit(url).path
        if role in ('AXHeading','AXButton','AXStaticText'):
            text = str(attr(node,'AXTitle') or attr(node,'AXDescription') or attr(node,'AXValue') or '')
            events.append((role,text))
        stack.extend(reversed(attr(node,'AXChildren') or []))
    raise RuntimeError('Page exceeds probe limit')


def run(day, limit):
    import claude_mac as mac
    from wechat import attr
    from time import sleep
    targets = candidates(day)
    with mac.task_window('https://chatgpt.com/') as (window,_):
        sleep(5)
        area,url = mac.window_page(window,attr)
        if url!='https://chatgpt.com/':
            raise RuntimeError('Unexpected ChatGPT home page')
        links,_ = inspect(area,attr)
        projects = {k:v for k,v in links.items() if urlsplit(v).path.startswith('/g/g-p-')}
        print(json.dumps(dict(day=str(day),visited=len(targets),sidebar=len(links),
                              sidebar_matches=len(targets.keys() & links.keys()),projects=len(projects))),flush=True)
        selected = list(targets)[:limit]
        extra = next((k for k in projects if k not in targets),None)
        if extra:
            selected.append(extra)
        for key in selected:
            try:
                mac.navigate(window,links.get(key) or targets[key])
                sleep(5)
                samples = []
                for _ in range(2):
                    area,url = mac.window_page(window,attr)
                    if chat_id(url)!=key:
                        raise RuntimeError('Conversation unavailable')
                    samples.append(inspect(area,attr)[1])
                    sleep(1)
                users,replies = samples[-1]
                print(json.dumps(dict(visited=key in targets,sidebar=key in links,project=key in projects,
                    users=len(users),replies=len(replies),stable=bool(users) and samples[0]==samples[1])),flush=True)
            except RuntimeError as error:
                print(json.dumps(dict(unavailable=type(error).__name__)),flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('day',type=date.fromisoformat)
    parser.add_argument('--limit',type=int,choices=range(1,11),default=3)
    args=parser.parse_args()
    run(args.day,args.limit)
