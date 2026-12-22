"""Batch upload and per-source checkpoints for PQM Collector."""
import json
import os
from datetime import datetime, timedelta
from itertools import islice
from pathlib import Path
from urllib.parse import urlsplit

from collector import START

DATA = Path.home()/".pqm-activity"
STATE_FILE = "activity-state.json"


def send(http, config, feed, rows):
    key = config["key"]
    host = urlsplit(key).hostname
    if not host or not host.endswith(".neon.tech"):
        raise ValueError("expected Neon connection")
    body = {"query": "select activity.ingest($1,$2,$3::jsonb) as added",
            "params": [config["computer"], feed, json.dumps(rows)]}
    if feed == "names":
        body = {"query":"select activity.label_handles($1,$2::jsonb) as added",
                "params":[config["computer"],json.dumps(rows)]}
    if feed == "facebook_names":
        body = {"query":"select activity.label_facebook($1,$2::jsonb) as added",
                "params":[config["computer"],json.dumps(rows)]}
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
    while batch := list(islice(rows, 500)):
        total += len(batch)
        newest = max([newest]+[r["at"] for r in batch], key=lambda x:
                     datetime.fromisoformat(x) if x else datetime.min.replace(tzinfo=START.tzinfo))
        if upload:
            added += send(http, config, feed, batch)
    print(label, total, "seen,", added if upload else "preview only", "inserted" if upload else "")
    if upload:
        state[label] = {"checked": end.isoformat(), "newest": newest}
        tmp = DATA/f"activity-state-{os.getpid()}.tmp"
        tmp.write_text(json.dumps(state, indent=2), encoding="utf8")
        tmp.replace(DATA/STATE_FILE)
