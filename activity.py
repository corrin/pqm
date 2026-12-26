"""Batch upload and per-source checkpoints for PQM Collector."""
import json
import os
from datetime import datetime, timedelta
from itertools import batched
from pathlib import Path

from collector import START, neon_row

DATA = Path.home()/".pqm-activity"
STATE_FILE = "activity-state.json"


def send(http, config, feed, rows):
    labels = {"names": "select activity.label_handles($1,$2::jsonb) as added",
              "facebook_names": "select activity.label_facebook($1,$2::jsonb) as added"}
    query = labels.get(feed, "select activity.ingest($1,$2,$3::jsonb) as added")
    params = [config["computer"], json.dumps(rows)]
    if feed not in labels:
        params.insert(1, feed)
    return int(neon_row(http, config["key"], query, params)["added"])


def collect(http, config, state, label, feed, read, end, upload, days=4, backfill=False):
    old = state.get(label, {})
    start = None
    if old.get("checked") and not backfill:
        start = datetime.fromisoformat(old["checked"])-timedelta(days=days)
    rows = read(start, end)
    total = added = 0
    newest = old.get("newest")
    for batch in batched(rows, 500):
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
