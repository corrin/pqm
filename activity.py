# /// script
# requires-python = ">=3.11"
# dependencies = ["beeper-desktop-api>=5,<7", "httpx>=0.28,<1", "keyring>=25"]
# ///
"""Collect desktop facts. Preview locally unless --send is given."""
import argparse
import json
import os
import sys
from collections import Counter
from datetime import UTC, datetime, timedelta
from getpass import getpass
from itertools import islice
from pathlib import Path
from urllib.parse import urlsplit

import httpx

from chrome_history import EPOCH, profiles, visits

DATA = Path(os.environ.get("CHATLOG_DATA") or Path.home()/".chatlog-data")
STATE_FILE = "activity-state.json"
NETWORKS = {"whatsapp": "whatsapp", "signal": "signal", "facebook": "facebook",
            "messenger": "facebook", "meta": "facebook", "discordgo": "discord", "discord": "discord"}


def secret(name):
    if name in os.environ:
        return os.environ[name]
    import keyring
    return keyring.get_password("pqm-activity", name)


def beeper(client, account, app, start, end):
    chats = {}
    params = dict(account_ids=[account], date_before=end, include_muted=True, exclude_low_priority=False)
    if start:
        params["date_after"] = start - timedelta(milliseconds=1)
    for m in client.messages.search(**params):
        if m.account_id != account or m.is_deleted or m.is_hidden or m.timestamp >= end:
            continue
        if start and m.timestamp < start:
            continue
        if m.is_sender is None:
            raise ValueError("unknown sender direction")
        if m.chat_id not in chats:
            c = client.chats.retrieve(m.chat_id)
            chats[m.chat_id] = (c.title, c.type == "group",
                                {p.id: p.full_name or p.username for p in c.participants.items})
        title, group, names = chats[m.chat_id]
        yield dict(app=app, account_id=account, chat_id=m.chat_id, message_id=m.id,
                   at=m.timestamp.astimezone(UTC).isoformat(), chat=title,
                   person_id=m.sender_id, person=m.sender_name or names.get(m.sender_id),
                   from_me=m.is_sender, is_group=group, chars=len(m.text) if m.text is not None else None)


def bluebubbles(http, start, end, url, password):
    host = urlsplit(url)
    if not password or host.username or host.query or host.fragment or not host.hostname or (
            host.scheme != "https" and not (host.scheme == "http" and
            host.hostname in ("localhost","127.0.0.1","::1"))):
        raise ValueError("BlueBubbles needs HTTPS or localhost and a password")
    params = dict(password=password, sort="DESC", limit=100, offset=0, before=int(end.timestamp()*1000))
    params["with"] = "chats,handle"
    if start:
        params["after"] = int(start.timestamp()*1000)-1
    previous = None
    while True:
        doc = http.get(url.rstrip("/")+"/api/v1/message", params=params).raise_for_status().json()
        page = doc["data"]
        if not page:
            return
        if previous == page[0]["guid"]:
            raise RuntimeError("repeated BlueBubbles page")
        previous = page[0]["guid"]
        for m in page:
            at = datetime.fromtimestamp(m["dateCreated"]/1000, UTC)
            if start and at < start:
                return
            if at >= end or m.get("associatedMessageGuid"):
                continue
            c = m["chats"][0]
            handle = m.get("handle") or {}
            mine = m["isFromMe"]
            group = c["guid"].split(";")[1:2]
            yield dict(app="bluebubbles", account_id="default", chat_id=c["guid"],
                       message_id=m["guid"], at=at.isoformat(), chat=c.get("displayName"),
                       person_id=m.get("destinationCallerId") if mine else handle.get("address"),
                       person=None if mine else handle.get("displayName"), from_me=mine,
                       is_group={"+": True, "-": False}.get(group[0]) if group else None,
                       chars=len(m["text"]) if m.get("text") is not None else None)
        params["offset"] += len(page)


def send(http, config, feed, rows):
    key = config["key"]
    host = urlsplit(key).hostname
    if not host or not host.endswith(".neon.tech"):
        raise ValueError("expected Neon connection")
    body = {"query": "select activity.ingest($1,$2,$3::jsonb) as added",
            "params": [config["computer"], feed, json.dumps(rows)]}
    response = http.post("https://api."+host.split(".",1)[1]+"/sql",
                         headers={"Neon-Connection-String": key}, json=body).raise_for_status()
    return int(response.json()["rows"][0]["added"])


def collect(http, config, state, label, feed, read, end, upload, days=4, backfill=False):
    old = state.get(label, {})
    start = None
    if old.get("checked") and not backfill:
        start = datetime.fromisoformat(old["checked"])-timedelta(days=days)
    rows = iter(read(start, end))
    total = added = 0
    newest = old.get("newest")
    synced = Counter()
    while batch := list(islice(rows, 500)):
        total += len(batch)
        synced.update(r["from_device"] for r in batch if r.get("from_device"))
        newest = max([newest or ""]+[r["at"] for r in batch], key=lambda x:
                     datetime.fromisoformat(x) if x else EPOCH)
        if upload:
            added += send(http, config, feed, batch)
    print(label, total, "seen,", added if upload else "preview only", "inserted" if upload else "")
    if feed == "chrome":
        mapping = config.get("devices", {})
        print("Synced visits by device:", {mapping.get(g, g): n for g,n in synced.items()})
    if upload:
        state[label] = {"checked": end.isoformat(), "newest": newest,
                        "devices": sorted(set(old.get("devices", [])) | set(synced))}
        tmp = DATA/f"activity-state-{os.getpid()}.tmp"
        tmp.write_text(json.dumps(state, indent=2), encoding="utf8")
        tmp.replace(DATA/STATE_FILE)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["collect","status"], default="collect", nargs="?")
    parser.add_argument("--send", action="store_true")
    parser.add_argument("--setup", choices=["beeper", "bluebubbles"])
    parser.add_argument("--chrome-root", type=Path)
    parser.add_argument("--only", choices=["chrome","beeper","bluebubbles"])
    parser.add_argument("--backfill", action="store_true")
    args = parser.parse_args()
    if args.setup:
        import keyring
        names = ["BEEPER_ACCESS_TOKEN"] if args.setup == "beeper" else ["BLUEBUBBLES_URL","BLUEBUBBLES_PASSWORD"]
        for name in names:
            value = getpass(name + ": ").strip()
            if not value:
                parser.error("empty setting")
            keyring.set_password("pqm-activity", name, value)
        return
    config = json.loads((DATA/"config.json").read_text(encoding="utf8"))
    prefs = DATA/"activity.json"
    if prefs.exists():
        settings = json.loads(prefs.read_text(encoding="utf8"))
        config.update({k: settings[k] for k in ("skip_sites","devices") if k in settings})
    path = DATA/STATE_FILE
    state = json.loads(path.read_text(encoding="utf8")) if path.exists() else {}
    if args.command == "status":
        print(config["computer"], "last acknowledged by this installation (UTC)")
        for label, row in sorted(state.items()):
            print(label, row["newest"] or "no rows", "checked", row["checked"])
            for guid in row.get("devices", []):
                print("  synced from", config.get("devices", {}).get(guid, guid))
        if not state:
            print("No completed uploads")
        return
    failed = False
    end = datetime.now(UTC)

    def report(label, exc):
        nonlocal failed
        failed = True
        # URLs in HTTP errors can contain BlueBubbles credentials.
        print(label, type(exc).__name__, getattr(getattr(exc,"response",None),"status_code",""),
              file=sys.stderr)

    with httpx.Client(timeout=60, trust_env=False) as http:
        def run(label, feed, read):
            try:
                collect(http, config, state, label, feed, read, end, args.send, backfill=args.backfill)
            except Exception as exc:
                report(label, exc)

        if args.only in (None,"chrome"):
            try:
                root = args.chrome_root
                if root is None:
                    root = (Path.home()/"Library/Application Support/Google/Chrome" if sys.platform == "darwin"
                            else Path(os.environ["LOCALAPPDATA"])/"Google/Chrome/User Data")
                histories = profiles(root)
                if not histories:
                    raise FileNotFoundError("no profiles")
                for history in histories:
                    run("chrome/"+history.parent.name, "chrome", lambda start,end: visits(
                        history, start or EPOCH, end, config.get("skip_sites", [])))
            except Exception as exc:
                report("chrome", exc)

        if args.only in (None,"beeper"):
            try:
                from beeper_desktop_api import BeeperDesktop
                token = secret("BEEPER_ACCESS_TOKEN")
                if not token:
                    print("Missing --setup beeper", file=sys.stderr)
                    failed = True
                else:
                    with BeeperDesktop(access_token=token, base_url="http://localhost:23373",
                                       http_client=httpx.Client(timeout=45, trust_env=False)) as client:
                        found = False
                        for a in client.accounts.list():
                            app = NETWORKS.get(a.bridge.type.lower()) or NETWORKS.get((a.network or "").lower())
                            if not app:
                                continue
                            found = True
                            print(app, a.bridge.provider, a.status)
                            if a.status not in ("connected","backfilling"):
                                failed = True
                                continue
                            run(app+"/"+a.account_id, "messages", lambda start,end:
                                beeper(client, a.account_id, app, start, end))
                        if not found:
                            raise RuntimeError("no accounts")
            except Exception as exc:
                report("beeper", exc)

        if args.only in (None,"bluebubbles"):
            try:
                url = secret("BLUEBUBBLES_URL")
                if url:
                    run("bluebubbles","messages",lambda start,end:
                        bluebubbles(http,start,end,url,secret("BLUEBUBBLES_PASSWORD")))
                elif args.only:
                    print("Missing --setup bluebubbles", file=sys.stderr)
                    failed = True
            except Exception as exc:
                report("bluebubbles", exc)
    return int(failed)


if __name__ == "__main__":
    sys.exit(main())
