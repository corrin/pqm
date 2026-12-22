"""Collect visits Chrome has delivered to this Mac from enrolled devices."""
import fcntl
import json
import os
import sys
from datetime import UTC, datetime
from pathlib import Path

import httpx

ROOT = Path.home()/".pqm-activity"
os.environ["CHATLOG_DATA"] = str(ROOT)
import activity
from chrome_history import profiles, visits, EPOCH

activity.STATE_FILE = "chrome-state.json"


def main():
    os.umask(0o077)
    lock = (ROOT/"chrome.lock").open("a")
    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    cfg = json.loads((ROOT/"config.json").read_text())
    prefs = ROOT/"activity.json"
    skip = json.loads(prefs.read_text()).get("skip_sites", []) if prefs.exists() else []
    devices = json.loads((ROOT/"chrome-devices.json").read_text())
    if not devices or not all(isinstance(k,str) and k and isinstance(v,str) and v for k,v in devices.items()):
        raise ValueError("No enrolled Chrome device")
    cfg["devices"] = devices
    state_path = ROOT/activity.STATE_FILE
    state = json.loads(state_path.read_text()) if state_path.exists() else {}
    end = datetime.now(UTC)
    histories = profiles(Path.home()/"Library/Application Support/Google/Chrome")
    print(end.isoformat(), "profiles", len(histories))
    failed = not histories
    seen = 0
    with httpx.Client(timeout=60,trust_env=False) as http:
        for h in histories:
            def read(start, stop):
                nonlocal seen
                for row in visits(h, EPOCH, stop, skip, origins=devices):
                    seen += 1
                    yield row
            try:
                # Sync can deliver a visit long after its event time.
                activity.collect(http,cfg,state,"chrome/"+h.parent.name,"chrome",
                                 read,end,"--send" in sys.argv,backfill=True)
            except Exception as exc:
                failed = True
                print(h.parent.name,type(exc).__name__)
    print("scan failed" if failed else ("matched" if seen else "waiting for synced visits"), seen)
    return int(failed)


if __name__ == "__main__":
    raise SystemExit(main())
