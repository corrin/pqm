"""Check the signed collector's acknowledgements without needing its privacy grants."""
import json
import os
import subprocess
import time
from datetime import datetime, UTC, timedelta

import httpx

from collector import ROOT, Writer, read

SOURCES = {"apple":"Messages", "calls":"Calls", "signal":"Signal"}


def attempts(state, lines):
    results = {}
    for src in SOURCES:
        checked = state.get(src, {}).get("checked")
        if checked:
            results[src] = (datetime.fromisoformat(checked), None)
    at = code = None
    for line in lines:
        parts = line.split()
        if len(parts) == 3 and parts[-1] in ("background", "authorization"):
            at = datetime.fromisoformat(parts[0])
            code = None
        elif line.startswith("Signal Keychain status ") and parts[-1].lstrip("-").isdigit():
            code = "Keychain" + parts[-1]
        elif at and len(parts) >= 3 and parts[0] in SOURCES and parts[2].endswith(".py"):
            src = parts[0]
            if src not in results or results[src][0] < at:
                results[src] = at, (code if src=="signal" and code else parts[1])
    return results


def snapshot():
    with (ROOT/"runs.log").open("rb") as f:
        f.seek(max(0, os.fstat(f.fileno()).st_size-32768))
        lines = f.read().decode(errors="replace").splitlines()
    state = ROOT/"activity-state.json"
    return attempts(read(state) if state.exists() else {}, lines)


def due(results, now):
    morning = now.astimezone().hour == 5 and 10 <= now.astimezone().minute < 45
    for src in SOURCES:
        if src not in results:
            return True
        at, error = results[src]
        if now-at >= timedelta(minutes=9 if error else 20 if morning else 60):
            return True
    return False


def main():
    os.umask(0o077)
    results = snapshot()
    if due(results, datetime.now(UTC)):
        target = f"gui/{os.getuid()}/local.pqm.activity"
        subprocess.run(["launchctl","kickstart",target], check=True)
        for _ in range(60):
            time.sleep(2)
            job = subprocess.check_output(["launchctl","print",target], text=True)
            if "state = running" not in job:
                break
        results = snapshot()
    cache = ROOT/"activity-reported.json"
    sent = read(cache) if cache.exists() else {}
    failed = False
    with httpx.Client(timeout=30, trust_env=False) as client:
        writer = Writer(client)
        for src, label in SOURCES.items():
            at, error = results.get(src,(datetime.now(UTC),"MissingCheckpoint"))
            data = [None,at.isoformat(),None,error]
            failed |= bool(error)
            if sent.get(src) != data:
                writer.send(src,label,"scan",data)
                sent[src] = data
                tmp = cache.with_suffix(".tmp")
                tmp.write_text(json.dumps(sent))
                tmp.replace(cache)
    return int(failed)


if __name__ == "__main__":
    raise SystemExit(main())
