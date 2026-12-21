#!/usr/bin/env python3
"""Node 1 of the pipeline: raw facts in, one plain list of clues out. No opinions about what he was doing.

    python3 clues.py --dir RUN_DIR          reads the csv files below, writes clues.json

    chats.csv     at,tool,folder,session     messages he typed
    seen.csv      at,address,zone            his phone; zone home, a zone's name, or not_home
    car.csv       at,km                      km his car drove in the 5 minutes from `at`
    readings.csv  entity_id,at,mean,max,change    5-minute readings: appliances, his steps
    states.csv    entity_id,at,state         dishwasher, bedroom light
    did.csv       at,source,text,minutes     single things he did, known by when they ended: mail sent, a receipt, a
                                             workout, a ticked task. minutes only for one that took real time
    events.csv    start,end,title            calendar events that really happened, never pqm blocks
    told.csv      start,end,what             what he said, oldest first
Any of them may be missing. Times are naive NZ time.

A clue: {start, end, source, who, what}. who is "him", or "home" when it could have been anyone in the house.
"""
from __future__ import annotations

import argparse
import csv
import json
from collections import defaultdict
from datetime import datetime, timedelta
from pathlib import Path

M = lambda n: timedelta(minutes=n)
HOME = {"home", "Otitori"}            # the Otitori zone is his own street
MOVING = M(8)                         # the phone reports about every 5 minutes on the move, not at all when still
CHAT_GAP, CHAT_TAIL = M(15), M(5)     # from one message to the next; after the last one
APPLIANCES = {                        # part of the entity id: name, watts that mean it's working
    "ch15_power": ("hob", 100), "ch13_power": ("oven", 300),
    "washing_machine": ("washing machine", 30), "dryer": ("dryer", 100)}


def ts(s) -> datetime:
    return datetime.fromisoformat(s)


def rows(d: Path, name: str) -> list[dict]:
    p = d / name
    return list(csv.DictReader(open(p, encoding="utf-8"))) if p.exists() else []


def clue(a, b, source, what, who="him", **extra) -> dict:
    return {"start": a, "end": b, "source": source, "who": who, "what": what, **extra}


def street(address: str) -> str:
    return address.replace("\n", ", ").split(",")[0].strip()


def outings(seen, car) -> list[dict]:
    """Each time away from home, as one clue with its stops."""
    pts = [(ts(p["at"]), p["address"], p["zone"] in HOME) for p in seen]
    out, i = [], 0
    while i < len(pts):
        if pts[i][2]:
            i += 1
            continue
        j = i
        while j + 1 < len(pts) and not pts[j + 1][2]:
            j += 1
        back = pts[j + 1][0] if j + 1 < len(pts) else pts[j][0]
        away = pts[i:j + 1] + [(back, "", True)]
        stops = [{"start": a[0], "end": b[0], "at": street(a[1])} for a, b in zip(away, away[1:]) if b[0] - a[0] > MOVING]
        if back - pts[i][0] >= M(5):              # shorter is the phone drifting over the fence
            out.append(clue(pts[i][0], back, "phone", "away from home", stops=stops, km=0.0))
        i = j + 1
    for c in car:  # the car can report its distance well after the drive, so it belongs to the latest outing begun by then
        o = next((o for o in reversed(out) if o["start"] - M(6) <= ts(c["at"])), None)
        if o and o["start"].date() == ts(c["at"]).date():
            o["km"] = round(o["km"] + float(c["km"]), 1)
    return out


def chat_spells(chats) -> list[dict]:
    """On one clock: each message holds his attention until the next, whichever tool or folder that's in."""
    out = []
    cs = sorted(chats, key=lambda c: c["at"])
    for c, nxt in zip(cs, cs[1:] + [None]):
        a = ts(c["at"])
        b = ts(nxt["at"]) if nxt and ts(nxt["at"]) - a <= CHAT_GAP else a + CHAT_TAIL
        folder = c["folder"].replace("\\", "/").rstrip("/").split("/")[-1]
        if out and out[-1]["end"] == a and out[-1]["what"] == folder:
            out[-1]["end"] = b
        elif b > a:
            out.append(clue(a, b, "ai chat", folder, tool=c["tool"]))
    return out


def appliance_runs(readings) -> list[dict]:
    on = defaultdict(list)
    for r in readings:
        name = next((v for k, v in APPLIANCES.items() if k in r["entity_id"]), None)
        if name and float(r["mean"] or 0) > name[1]:
            on[name[0]].append(ts(r["at"]))
    out = []
    for name, times in on.items():
        run = None
        for t in sorted(times):
            if run and t - run["end"] <= M(15):
                run["end"] = t + M(5)
            else:
                run = clue(t, t + M(5), "house", name, "home")
                out.append(run)
    return out


def steps(readings) -> list[dict]:
    """The phone reports steps in lumps, so a lump belongs to the whole time since the last one, not to its 5 minutes."""
    out, prev = [], None
    for r in sorted((r for r in readings if "steps" in r["entity_id"] and float(r["change"] or 0) > 0), key=lambda r: r["at"]):
        end = ts(r["at"]) + M(5)
        start = prev if prev and prev.date() == end.date() else end - M(5)
        if float(r["change"]) >= 500:
            out.append(clue(start, end, "steps", "steps since the last report", steps=round(float(r["change"]))))
        prev = end
    return out


def collect(d: Path) -> list[dict]:
    readings = rows(d, "readings.csv")
    out = outings(rows(d, "seen.csv"), rows(d, "car.csv")) + chat_spells(rows(d, "chats.csv"))
    out += appliance_runs(readings) + steps(readings)
    for s in rows(d, "states.csv"):
        at = ts(s["at"])
        if "dishwasher" in s["entity_id"] and s["state"] == "run":
            out.append(clue(at, at, "house", "dishwasher started", "home"))
        elif "master_bedroom" in s["entity_id"]:
            out.append(clue(at, at, "light", f"bedroom light {s['state']}"))
    out += [clue(ts(r["at"]) - M(int(r.get("minutes") or 0)), ts(r["at"]), r["source"], r["text"]) for r in rows(d, "did.csv")]
    out += [clue(ts(r["start"]), ts(r["end"]), "calendar", r["title"]) for r in rows(d, "events.csv")]
    out += [clue(ts(r["start"]), ts(r["end"]), "he said", r["what"]) for r in rows(d, "told.csv")]
    return sorted(out, key=lambda c: c["start"])


def load(p: Path) -> list[dict]:
    fix = lambda c: {**c, "start": ts(c["start"]), "end": ts(c["end"]),
                     **({"stops": [fix(s) for s in c["stops"]]} if "stops" in c else {})}
    return [fix(c) for c in json.loads(p.read_text())]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    d = Path(ap.parse_args().dir)
    cs = collect(d)
    (d / "clues.json").write_text(json.dumps(cs, indent=1, default=lambda x: x.isoformat()))
    for c in cs:
        extra = "; ".join([f"{s['at']} {s['start']:%H:%M}-{s['end']:%H:%M}" for s in c.get("stops", [])]
                          + [f"{c[k]} {k}" for k in ("km", "steps") if c.get(k)])
        print(f"{c['start']:%a %d %H:%M}-{c['end']:%H:%M} {c['source']:9} {c['who']:4} {c['what']}{'  (' + extra + ')' if extra else ''}")


if __name__ == "__main__":
    main()
