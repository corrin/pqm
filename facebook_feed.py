"""Read personal Messenger events using the enrolled Mac account."""
import json
import os
import sqlite3
import sys
import threading
from contextlib import closing, redirect_stderr, redirect_stdout
from datetime import UTC, datetime, timedelta
from time import monotonic
from pathlib import Path

import httpx

from activity import send
from collector import ROOT, START, Writer, read
from facebook_session import session


class SignInRequired(PermissionError):
    pass


def fact(account, event):
    if event.get("type") not in ("message", "e2eeMessage"):
        return
    data = event["data"]
    sender, thread, ms = (data[k] for k in ("senderId","threadId","timestampMs"))
    if not all(type(x) is int and x > 0 for x in (sender,thread,ms)) or not data["id"]:
        raise ValueError("Missing Messenger identifier or timestamp")
    at = datetime(1970,1,1,tzinfo=UTC)+timedelta(milliseconds=ms)
    if at < START:
        return
    body = data.get("text")
    return dict(app="facebook", account_id=account, message_id=str(data["id"]),
                at=at.isoformat(), chat_id=str(thread), chat=data.get("threadName") or None,
                person_id=str(sender), from_me=str(sender)==account,
                chars=len(body) if isinstance(body,str) else None)


def flush(db, client, cfg):
    n = 0
    while batch := db.execute("select rowid,payload from pending order by rowid limit 500").fetchall():
        send(client,cfg,"messages",[json.loads(row[1]) for row in batch])
        with db:
            db.executemany("delete from pending where rowid=?",[(row[0],) for row in batch])
        n += len(batch)
    return n


def report(writer, count, error):
    writer.send("facebook","Messenger live connection","scan",
                [None,datetime.now(UTC).isoformat(),count,error])


def listen(writer, client):
    from fbchat_v2._messaging._listening_e2ee import listeningE2EEEvent
    cfg = read(ROOT/"config.json")
    queue = ROOT/"facebook-pending.db"
    with closing(sqlite3.connect(queue)) as db:
        db.execute("create table if not exists pending(payload text not null)")
        flush(db,client,cfg)
        if not (ROOT/"facebook-owner").is_file():
            raise SignInRequired("Sign in required")
        account, auth = session()
        binary = Path(sys._MEIPASS)/"bridge-updated" if getattr(sys,"frozen",False) else ROOT/"facebook-env/bridge-updated"
        listener = listeningE2EEEvent({"cookieFacebook":auth},
                    binary_path=str(binary),
                    e2ee_memory_only=False, device_path=str(ROOT/"facebook-device.db"))
        failed = threading.Event()
        changed = threading.Event()

        @listener.on_message
        def receive(event):
            try:
                row = fact(account,event)
                if row:
                    with closing(sqlite3.connect(queue)) as out, out:
                        out.execute("insert into pending values(?)",(json.dumps(row),))
                    changed.set()
            except Exception:
                failed.set()
                changed.set()

        def connect():
            try:
                listener.connect_mqtt_blocking()
            except Exception as exc:
                # A library traceback may contain the remote response.
                print(type(exc).__name__, file=sys.__stderr__, flush=True)
                changed.set()

        thread = threading.Thread(target=connect,daemon=True)
        thread.start()
        try:
            last = None
            while thread.is_alive():
                if not listener.wait_until_connected(90, require_e2ee=True):
                    raise ConnectionError("Encrypted listener unavailable")
                if failed.is_set():
                    raise ValueError("Event rejected")
                changed.clear()
                count = flush(db,client,cfg)
                if count or last is None or monotonic()-last >= 300:
                    report(writer,count,None)
                    last = monotonic()
                changed.wait(15)
            raise ConnectionError("Listener stopped")
        finally:
            listener.stop()


def main():
    os.umask(0o077)
    with httpx.Client(timeout=45,trust_env=False) as client:
        writer = Writer(client)
        try:
            with open(os.devnull,"w") as sink, redirect_stdout(sink), redirect_stderr(sink):
                listen(writer,client)
        except Exception as exc:
            print(datetime.now(UTC).isoformat(),type(exc).__name__,flush=True)
            report(writer,0,type(exc).__name__)
            return 1


if __name__ == "__main__":
    raise SystemExit(main())
