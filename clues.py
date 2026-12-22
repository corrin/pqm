#!/usr/bin/env python3
"""Node 1 of the pipeline: raw facts in, one plain list of clues out. No opinions about what he was doing.

    python3 clues.py --dir RUN_DIR          reads the csv files below, writes clues.json

    chats.csv     at,tool,folder,session     messages he typed
    positions.csv at,source,lat,lon,accuracy    where his phone and his car were; source is phone or car, accuracy in metres
    places.csv    name,lat,lon,radius        places with a name; one must be called home
    seen.csv      at,address                 the phone's nearest street address: only to describe a place with no name yet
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
import math
from collections import defaultdict
from datetime import datetime, timedelta
from pathlib import Path

M = lambda n: timedelta(minutes=n)
STOP = M(8)                           # this long in one spot is a stop
SPOT = 200                            # metres: readings this close together are one spot
VAGUE = 150                           # metres: a reading less accurate than this says nothing useful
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


def metres(a, b) -> float:
    x = math.radians(b[1] - a[1]) * math.cos(math.radians((a[0] + b[0]) / 2))
    return 6371000 * math.hypot(x, math.radians(b[0] - a[0]))


def name_of(spot, places) -> str | None:
    near = [(metres(spot, (float(p["lat"]), float(p["lon"]))), p) for p in places]
    near = [(m, p["name"]) for m, p in near if m <= float(p["radius"])]
    return min(near)[1] if near else None


def outings(positions, places, seen, car) -> list[dict]:
    """Each time his phone was away from home, as one clue with its stops. Only coordinates decide where he was."""
    pts = sorted((ts(p["at"]), p["source"], (float(p["lat"]), float(p["lon"]))) for p in positions
                 if float(p["accuracy"] or 0) <= VAGUE)
    if pts and not any(p["name"] == "home" for p in places):
        raise ValueError("places.csv has no place called home")
    phone = [p for p in pts if p[1] == "phone"]
    out, i = [], 0
    while i < len(phone):
        if name_of(phone[i][2], places) == "home":
            i += 1
            continue
        j = i
        while j + 1 < len(phone) and name_of(phone[j + 1][2], places) != "home":
            j += 1
        start, back = phone[i][0], phone[j + 1][0] if j + 1 < len(phone) else phone[j][0]
        # the car knows better than the phone where they stopped, as long as it's with him
        trail = [p for p in pts if start <= p[0] < back and (p[1] == "phone" or any(
            q[1] == "phone" and abs(q[0] - p[0]) <= M(15) and metres(q[2], p[2]) <= 1000 for q in pts))]
        stops, k = [], 0
        while k < len(trail):
            e = k
            while e + 1 < len(trail) and metres(trail[k][2], trail[e + 1][2]) <= SPOT:
                e += 1
            until = trail[e + 1][0] if e + 1 < len(trail) else back
            if until - trail[k][0] >= STOP:
                spot = next((p[2] for p in reversed(trail[k:e + 1]) if p[1] == "car"), trail[e][2])
                stops.append({"start": trail[k][0], "end": until, "lat": spot[0], "lon": spot[1],
                              "at": name_of(spot, places), "near": nearest_address(seen, trail[k][0], until)})
            k = e + 1
        if back - start >= M(5):
            out.append(clue(start, back, "phone", "away from home", stops=stops, km=0.0))
        i = j + 1
    for c in car:  # the car can report its distance well after the drive, so it belongs to the latest outing begun by then
        o = next((o for o in reversed(out) if o["start"] - M(6) <= ts(c["at"])), None)
        if o and o["start"].date() == ts(c["at"]).date():
            o["km"] = round(o["km"] + float(c["km"]), 1)
    return out


def nearest_address(seen, a, b) -> str | None:
    return next((s["address"].replace("\n", ", ").split(",")[0].strip() for s in seen if a - M(1) <= ts(s["at"]) < b), None)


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
    out = outings(rows(d, "positions.csv"), rows(d, "places.csv"), rows(d, "seen.csv"), rows(d, "car.csv")) + chat_spells(rows(d, "chats.csv"))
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
        extra = "; ".join([f"{s['at'] or 'near ' + str(s['near'])} {s['start']:%H:%M}-{s['end']:%H:%M}" for s in c.get("stops", [])]
                          + [f"{c[k]} {k}" for k in ("km", "steps") if c.get(k)])
        print(f"{c['start']:%a %d %H:%M}-{c['end']:%H:%M} {c['source']:9} {c['who']:4} {c['what']}{'  (' + extra + ')' if extra else ''}")


if __name__ == "__main__":
    main()
