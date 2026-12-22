#!/usr/bin/env python3
"""Node 3 of the pipeline: whose time was it? Puts each block of the day sheets against one Todoist id.

    python3 assign.py --dir RUN_DIR          reads sheet-*.json and links.json, writes assigned.json

links.json: [{"thing_id": 13, "todoist_id": "..."}, {"sport": "Ride", "todoist_id": "..."}, {"site": "a.com", "todoist_id": "..."}]
Each row of assigned.json: {day, start, minutes, todoist_id, status, by}
  status  assigned   todoist_id says what it was for
          outside    getting up and dinner: not anyone's to plan
          unknown    nothing links it to anything yet; `by` is what needs a link, or null when nothing shows what he did
  by      the id that decided it: {"thing_id": 13}, {"sport": "Ride"} or {"site": "a.com"}
It matches ids and nothing else, and never decides whether an amount is too much or too little.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

OUTSIDE = ("getting up", "dinner")


def assign(sheets: list[dict], links: list[dict]) -> list[dict]:
    to = {}
    for l in links:
        [key] = [(k, l[k]) for k in ("thing_id", "sport", "site") if k in l]
        if key in to:
            raise ValueError(f"two links for {key}")
        to[key] = l["todoist_id"]
    out = []

    def row(s, b, minutes, key=None, status=None):
        got = to.get(key)
        out.append({"day": s["day"], "start": b["start"], "minutes": minutes, "todoist_id": got,
                    "status": status or ("assigned" if got else "unknown"), "by": {key[0]: key[1]} if key else None})

    for s in sheets:
        for b in s["blocks"]:
            if b["kind"] in OUTSIDE:
                row(s, b, b["minutes"], status="outside")
            elif b["kind"] == "computer":
                for w in b["workspaces"]:
                    row(s, b, w["minutes"], ("thing_id", w["thing_id"]))
                for w in b["sites"]:
                    row(s, b, w["minutes"], ("site", w["site"]))
            elif b["kind"] == "exercise":
                row(s, b, b["minutes"], ("sport", b["sport"]))
            else:
                row(s, b, b["minutes"], ("thing_id", b["place"]["thing_id"]) if b["place"] else None)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    d = Path(ap.parse_args().dir)
    sheets = [json.loads(p.read_text()) for p in sorted(d.glob("sheet-????-??-??.json"))]
    (d / "assigned.json").write_text(json.dumps(assign(sheets, json.loads((d / "links.json").read_text())), indent=1))
    print(d / "assigned.json")


if __name__ == "__main__":
    main()
