"""Read new WeChat messages from the app's window, because WeChat offers no other access on a Mac.

WeChat gives no message IDs. An ID is made from the chat, the time label above the message, its text
and its position among identical texts under that label, so reading a message again gives the same ID.
"""
import hashlib
import json
import re
import time
from collections import Counter
from datetime import datetime, timedelta

from collector import START
from pqm_runtime import ROOT, log_failure, private_text, save_private
from source_text import wording

STATE = "wechat-sync.json"
DAYS = ("Monday","Tuesday","Wednesday","Thursday","Friday","Saturday","Sunday")


class PageLost(Exception):
    """The next page shares no rows with the last, so messages could have been skipped."""


class TimeMissing(Exception):
    pass


class SenderUnreadable(Exception):
    pass


class WrongChat(Exception):
    pass


class TimeLimit(Exception):
    pass


def label_time(text, now):
    """Time shown above messages or in the chat list, or None. Labels are relative to the day they are read."""
    match = re.fullmatch(r"(?:(\d{4})[-/](\d{1,2})[-/](\d{1,2})|([A-Z][a-z]+))?\s*(?:(\d{1,2}):(\d{2}))?",text.strip())
    if not match or not match[0]:
        return None
    year, month, date, word, hour, minute = match.groups()
    day = now.replace(hour=0,minute=0,second=0,microsecond=0)
    if year:
        day = day.replace(year=int(year),month=int(month),day=int(date))
    elif word == "Yesterday":
        day -= timedelta(days=1)
    elif word in DAYS:
        day -= timedelta(days=(now.weekday()-DAYS.index(word)) % 7 or 7)
    elif word:
        return None
    at = day.replace(hour=int(hour or 0),minute=int(minute or 0))
    if not year and not word and at > now+timedelta(minutes=2):
        at -= timedelta(days=1)
    # Attach the UTC offset of that date, which differs across a daylight saving change.
    return at.replace(tzinfo=None).astimezone()


def summary(title, now):
    """Latest time and a fingerprint of a chat list row. The fingerprint changes when a message arrives."""
    parts = title.split("\n")
    at = None
    for i in reversed(range(1,len(parts))):
        at = label_time(parts[i],now) if parts[i].strip() else None
        if at:
            parts[i] = at.isoformat()
            break
    return at, hashlib.sha256("\n".join(parts).encode()).hexdigest()


def place(page, known, offset):
    """Offset between this page's row numbers and the known ones. It changes when WeChat loads older rows above."""
    def fits(shift):
        shared = [(known[i-shift],row) for i,row in page.items() if i-shift in known]
        return bool(shared) and all(old["text"]==row["text"] for old,row in shared)
    shifts = [offset]+sorted({i-k for i in page for k in known}-{offset},key=abs)
    for shift in shifts:
        if fits(shift):
            return shift
    raise PageLost


def group(rows, now):
    """Pair each message with the time label above it, oldest first. Messages above the first label are left out."""
    at, counts = None, Counter()
    for number in sorted(rows):
        row = rows[number]
        if not row["message"]:
            at = label_time(row["text"],now) or at
        elif at:
            key = (at,row["text"])
            counts[key] += 1
            yield number, at, counts[key]


def message_id(chat, at, text, nth):
    return hashlib.sha256(json.dumps([chat,at.isoformat(),text,nth]).encode()).hexdigest()


def read_chat(screen, chat, since, seen, deadline):
    """Scroll back to the last label already read. Returns (messages, complete)."""
    rows, offset, still = {}, 0, 0
    now = datetime.now().astimezone()
    complete = False
    while time.monotonic() < deadline:
        page = screen.page()
        if rows:
            offset = place(page,rows,offset)
        before = len(rows)
        for i,row in page.items():
            known = rows.setdefault(i-offset,row)
            known["sender"] = known.get("sender")
        # Only a message with its picture in view can be identified, so do this before scrolling on.
        for number,at,nth in list(group(rows,now)):
            row = rows[number]
            if at >= since and message_id(chat,at,row["text"],nth) in seen:
                row["sender"] = "seen"
        for i,row in page.items():
            known = rows[i-offset]
            if known["message"] and not known["sender"]:
                known["sender"] = screen.sender(row)
        labels = [label_time(r["text"],now) for r in rows.values() if not r["message"]]
        if any(at and (at < since or at == since and since > START) for at in labels):
            complete = True
            break
        still = still+1 if len(rows)==before else 0
        if still == 3:
            complete = True
            break
        screen.up()
    found = []
    for number,at,nth in group(rows,now):
        row = rows[number]
        if at < since or row["sender"] == "seen":
            continue
        if not row["sender"]:
            if complete:
                raise SenderUnreadable
            continue
        found.append(dict(id=message_id(chat,at,row["text"],nth),number=number,at=at,text=row["text"],
                          mine=row["sender"][0]=="right",name=row["sender"][1]))
    if complete and rows and not any(label_time(r["text"],now) for r in rows.values() if not r["message"]):
        raise TimeMissing
    return found, complete


def records(chat, found, is_group):
    for i,m in enumerate(found):
        # The label gives the minute the group of messages started. Milliseconds keep their order.
        yield dict(app="wechat",message_id=m["id"],account_id="default",chat_id=chat,chat=chat,
                   at=(m["at"]+timedelta(milliseconds=i)).isoformat(),from_me=m["mine"],is_group=is_group,
                   person_id=None if m["mine"] else m["name"],person=None if m["mine"] else m["name"],
                   chars=len(m["text"]),**wording(m["text"]))


def sync(screen, store, seconds=600):
    """Read every chat whose list row changed. Returns (messages stored, error)."""
    path = ROOT/STATE
    state = json.loads(private_text(path)) if path.exists() else {}
    deadline = time.monotonic()+seconds
    total, error = 0, None
    now = datetime.now().astimezone()
    changed = []
    for chat,title in screen.chats(lambda title: (at := summary(title,now)[0]) is not None and at < START):
        at, mark = summary(title,now)
        if (at is None or at >= START) and state.get(chat,{}).get("row") != mark:
            changed.append((chat,mark))
    for number,(chat,mark) in enumerate(changed,1):
        old = state.get(chat,{})
        since = datetime.fromisoformat(old["through"]) if old.get("through") else START
        try:
            if time.monotonic() > deadline:
                raise TimeLimit
            unread = screen.open(chat)
            try:
                found, complete = read_chat(screen,chat,since,set(old.get("seen",[])),deadline)
            finally:
                screen.close(chat)
                if unread:
                    screen.mark_unread(chat)
            others = {m["name"] for m in found if not m["mine"]}
            is_group = True if old.get("group") or others-{chat} else False if others else old.get("group")
            store(list(records(chat,found,is_group)))
            total += len(found)
            through = max([m["at"] for m in found],default=since) if complete else since
            # Messages can still arrive under the newest label, so its IDs are kept to recognise them.
            ids = [m["id"] for m in found if m["at"] >= through]
            keep = [] if through > since else old.get("seen",[])
            state[chat] = dict(row=mark if complete else None,through=through.isoformat(),seen=keep+ids,group=is_group)
            save_private(path,state)
            if not complete:
                raise TimeLimit
        except Exception as exc:
            log_failure(f"wechat chat {number} of {len(changed)}",exc)
            error = "ChatsUnreadable"
    print(now.isoformat(),"wechat",len(changed),"chats changed,",total,"messages",error or "ok",flush=True)
    return total, error
