"""Collect message events and calls from the enrolled Mac."""
import argparse
import json
import os
import fcntl
import sys
import traceback
from urllib.parse import urlsplit
import sqlite3
from contextlib import closing, redirect_stderr, redirect_stdout
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import typedstream

from activity import DATA, collect
from collector import START
from source_text import wording

LIB = Path.home() / "Library"
APPLE = datetime(2001, 1, 1, tzinfo=UTC)


def local(path):
    return closing(sqlite3.connect((LIB / path).as_uri() + "?mode=ro", uri=True, timeout=10))


def flag(value):
    return None if value is None else bool(value)


def apple_text(text, blob):
    if text is not None or not blob:
        return text
    try:
        obj = typedstream.unarchive_from_data(blob)
        if obj.clazz.name in (b"NSMutableAttributedString", b"NSAttributedString"):
            return obj.contents[0].values[0].value
    except Exception:
        pass
    return None


def messages(start, end):
    with local("Messages/chat.db") as db:
        for row in db.execute("""
            select m.service,m.guid,m.date,c.guid,c.display_name,c.style,
                   m.is_from_me,m.destination_caller_id,h.id,m.text,
                   case when m.text is null then m.attributedBody end
            from message m left join chat_message_join j on m.rowid=j.message_id
            left join chat c on c.rowid=j.chat_id left join handle h on h.rowid=m.handle_id
            where m.item_type=0 and coalesce(m.associated_message_type,0)=0
              and m.date>0 and m.date>=? and m.date<? and m.service in ('SMS','iMessage','RCS')
            """, (int(((start or APPLE)-APPLE).total_seconds()*1e9),
                  int((end-APPLE).total_seconds()*1e9))):
            service, mid, ns, cid, title, style, mine, own, other, text, blob = row
            body = apple_text(text, blob)
            yield dict(app=service.lower(), account_id="default", message_id=mid,
                       at=(APPLE+timedelta(microseconds=ns//1000)).isoformat(),
                       chat_id=cid, chat=title or None,
                       person_id=own if mine else other, person=None, from_me=bool(mine),
                       is_group={43: True, 45: False}.get(style), chars=len(body) if body is not None else None,
                       **({"withheld":"decode_failed"} if body is None and blob else wording(body)))


def calls(start, end):
    with local("Application Support/CallHistoryDB/CallHistory.storedata") as db:
        for row in db.execute("""
            select ZUNIQUE_ID,ZDATE,ZSERVICE_PROVIDER,ZCALLTYPE,ZADDRESS,ZNAME,
                   ZORIGINATED,ZANSWERED,ZDURATION from ZCALLRECORD
            where ZDATE>=? and ZDATE<?""",
            (((start or APPLE)-APPLE).total_seconds(), (end-APPLE).total_seconds())):
            uid, seconds, provider, kind, address, name, mine, answered, duration = row
            yield dict(call_id=uid, at=(APPLE+timedelta(seconds=seconds)).isoformat(),
                       provider=provider, call_type=kind, address=address, person=name,
                       from_me=flag(mine), answered=flag(answered), seconds=duration)


def signal_messages(start, end):
    import Security as sec
    from sigexport.data import get_signal_database
    query = {sec.kSecClass: sec.kSecClassGenericPassword,
             sec.kSecAttrService: "Signal Safe Storage",
             sec.kSecReturnData: True, sec.kSecMatchLimit: sec.kSecMatchLimitOne}
    if not INTERACTIVE:
        query[sec.kSecUseAuthenticationUI] = sec.kSecUseAuthenticationUIFail
    status, value = sec.SecItemCopyMatching(query, None)
    if status or not value:
        print("Signal Keychain status", status)
        raise PermissionError
    with open(os.devnull, "w") as sink, redirect_stdout(sink), redirect_stderr(sink):
        try:
            cursor = get_signal_database(LIB / "Application Support/Signal", bytes(value).decode(), None)
        except (Exception, SystemExit):
            raise PermissionError("Signal local database unavailable") from None
    with closing(cursor.connection):
        cursor.execute("pragma query_only=on")
        for row in cursor.execute("""
            select m.id,m.sent_at,m.conversationId,c.type,c.name,c.profileName,
                   m.type,m.sourceServiceId,p.profileName,m.body
            from messages m
            left join conversations c on c.id=m.conversationId
            left join conversations p on p.serviceId=m.sourceServiceId
            where m.type in ('incoming','outgoing') and m.sent_at>0
              and m.sent_at>=? and m.sent_at<? and m.conversationId is not null
            order by m.sent_at
            """, (int(start.timestamp()*1000) if start else 0, int(end.timestamp()*1000))):
            mid, ms, cid, kind, name, profile, direction, sender, person, body = row
            mine = direction == "outgoing"
            yield dict(app="signal", message_id=mid, account_id="default", chat_id=cid,
                       at=datetime.fromtimestamp(ms/1000, UTC).isoformat(),
                       chat=name if kind=="group" else profile, person_id=sender,
                       person=person, from_me=mine, is_group={"group":True,"private":False}.get(kind),
                       chars=len(body) if body is not None else None, **wording(body))


def main():
    global INTERACTIVE
    parser = argparse.ArgumentParser()
    parser.add_argument("--authorize", action="store_true")
    parser.add_argument("--send", action="store_true")
    parser.add_argument("--backfill", action="store_true")
    parser.add_argument("--only", choices=["apple","calls","signal"])
    args = parser.parse_args()
    INTERACTIVE = args.authorize
    lock = (DATA/"collector.lock").open("a")
    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    config = json.loads((DATA/"config.json").read_text())
    target = urlsplit(config["key"])
    if (target.hostname != "ep-crimson-bar-bfidxwry.c-5.us-west-2.aws.neon.tech"
            or target.username != "chat_writer" or target.path != "/neondb"):
        raise ValueError("Unexpected destination")
    path = DATA/"activity-state.json"
    state = json.loads(path.read_text()) if path.exists() else {}
    failed = False
    with httpx.Client(timeout=45, trust_env=False) as http:
        for label, feed, reader in [("apple","messages",messages), ("calls","calls",calls),
                                    ("signal","messages",signal_messages)]:
            if args.only and args.only != label:
                continue
            try:
                def window(start, end):
                    return reader(max(start, START) if start else START, end)
                collect(http, config, state, label, feed, window, datetime.now(UTC),
                        args.send, backfill=args.backfill)
            except Exception as error:
                frame = traceback.extract_tb(error.__traceback__)[-1]
                print(label, type(error).__name__, Path(frame.filename).name, frame.lineno,
                      getattr(getattr(error,"response",None),"status_code",""))
                failed = True
    raise SystemExit(int(failed))


def run():
    os.umask(0o077)
    with (DATA/"runs.log").open("a", buffering=1) as log, redirect_stdout(log), redirect_stderr(log):
        print(datetime.now(UTC).isoformat(), os.getpid(), "authorization" if "--authorize" in sys.argv else "background")
        try:
            main()
        except Exception as exc:
            print(type(exc).__name__)
            raise SystemExit(1)


if __name__ == "__main__":
    run()
