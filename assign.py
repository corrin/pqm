#!/usr/bin/env python3
"""Node 3 of the pipeline: whose time was it? Puts each block of the day sheets against one Todoist id.

    python3 assign.py --dir RUN_DIR          reads sheet-*.json, links.json, tree.json, writes assigned.json

links.json: [{"thing_id": 13, "todoist_id": "..."}, {"sport": "Ride", "todoist_id": "..."}, {"site": "a.com", "todoist_id": "..."}]
Each row of assigned.json: {day, start, minutes, todoist_id, project_id, branch_ids, kind, status, by}
  branch_ids  the id and everything above it, so any branch can add up its own time. Rest stands apart from the project it sits in
  status  classified  known purpose without a verified budget link
          assigned   todoist_id says what it was for
          outside    getting up and dinner: not anyone's to plan
          unknown    nothing links it to anything yet; `by` is what needs a link, or null when nothing shows what he did
  kind    rest or work: rest is anything in the rest branch, or what he said was rest
  by      the id that decided it: {"thing_id": 13}, {"sport": "Ride"}, {"site": "a.com"}, {"session_id": 12, "first_at": "..."} or {"told": true}
It matches ids and nothing else, and never decides whether an amount is too much or too little.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from datetime import datetime

from pqm_profile import PROFILE

FRIENDS = PROFILE.get("todoist", {}).get("friends", "friends")
EXERCISE = PROFILE.get("todoist", {}).get("exercise", "exercise")

OUTSIDE = ("getting up", "dinner")


def applies_to_block(block, span):
    return block["kind"] == "computer" or (
        block["kind"] == "at home" and bool({"context", "confirmed"}.intersection(span["sources"])))


def portions(b, spans):
    """Clip the single stream of estimated intervals and keep every gap explicit."""
    begin, finish = (datetime.fromisoformat(b[k]) for k in ('start','end'))
    cursor = begin
    for p in spans:
        if not applies_to_block(b, p):
            continue
        if not p["evidence"] or p["decision"] not in {"single", "shared", "foreground", "unresolved"}:
            raise ValueError("Invalid reconciliation evidence")
        if (p["ref"] is None) != (p["decision"] == "unresolved") or p["start"] >= p["end"]:
            raise ValueError("Invalid reconciliation interval")
        a = max(begin, datetime.fromisoformat(p['start']))
        z = min(finish, datetime.fromisoformat(p['end']))
        if a >= z:
            continue
        if a < cursor:
            raise ValueError('Overlapping purpose estimates')
        if a > cursor:
            yield cursor, a, None
        yield a, z, p
        cursor = z
    if cursor < finish:
        yield cursor, finish, None



def assign(sheets: list[dict], links: list[dict], tree: dict) -> list[dict]:
    nodes, to = {n["id"]: n for n in tree["nodes"]}, {}
    for l in links:
        [key] = [(k, l[k]) for k in ("thing_id", "sport", "site") if k in l]
        if key in to:
            raise ValueError(f"two links for {key}")
        to[key] = l["todoist_id"]
    out = []

    def line(i, stop=None):
        while i in nodes:
            yield i
            i = None if i == stop else nodes[i]["parent_id"]

    def add(day, start, minutes, got, by, status=None, kind=None):
        if got and got not in nodes:
            raise ValueError(f"{got} isn't in Todoist's tree: fix the link that names it")
        up = list(line(got))
        out.append({"day": day, "start": start, "minutes": minutes, "todoist_id": got, "project_id": up[-1] if up else None, "branch_ids": list(line(got, tree["rest_id"])),
                    "kind": kind or ("rest" if tree["rest_id"] in up else "work"), "status": status or ("assigned" if got else "unknown"), "by": by})

    def row(s, b, minutes, key=None, status=None):
        if b["kind"] != "exercise" and {FRIENDS, EXERCISE}.intersection(line(to.get(key))):
            raise ValueError("Location alone cannot establish social or exercise minutes")
        add(s["day"], b["start"], minutes, to.get(key), {key[0]: key[1]} if key else None, status)

    for s in sheets:
        for b in s["blocks"]:
            if b["kind"] in OUTSIDE:
                row(s, b, b["minutes"], status="outside")
            elif b["kind"] == "told":
                add(s["day"], b["start"], b["minutes"], b["told"]["todoist_id"], {"told": True}, kind=b["told"]["kind"])
            elif b["kind"] in ("computer", "at home"):
                for a, z, p in portions(b, s["purposes"]):
                    got = p["todoist_id"] if p else None
                    if {FRIENDS, EXERCISE}.intersection(line(got)):
                        raise ValueError("A computer session cannot establish social or exercise minutes")
                    by = {k:p[k] for k in ("ref","decision","evidence")} if p else (
                        {"screen": True} if b["kind"] == "computer" else None)
                    add(s["day"], a.isoformat(), (z-a).total_seconds()/60, got, by,
                        status="classified" if p and p["ref"] and not got else None)
            elif b["kind"] == "exercise":
                row(s, b, b["minutes"], ("sport", b["sport"]))
            else:
                row(s, b, b["minutes"], ("thing_id", b["place"]["thing_id"]) if b["place"] else None)
    return out


def read(p: Path, missing=None):
    return json.loads(p.read_text()) if missing is None or p.exists() else missing


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    d = Path(ap.parse_args().dir)
    sheets = [json.loads(p.read_text()) for p in sorted(d.glob("sheet-????-??-??.json"))]
    (d / "assigned.json").write_text(json.dumps(assign(sheets, read(d / "links.json"), read(d / "tree.json")), indent=1))
    print(d / "assigned.json")


if __name__ == "__main__":
    main()
