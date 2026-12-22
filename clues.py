#!/usr/bin/env python3
"""Node 1 of the pipeline: raw facts in, one plain list of clues out. No opinions about what he was doing.

    python3 clues.py --dir RUN_DIR          reads the json files below, writes clues.json

Exports of the tables of the same name (ids.sql), one json list of objects each:
    things      id,kind,name                 roles     role,thing_id           place_areas  thing_id,lat,lon,radius
    sensors     id,metric_id,thing_id,working_above
    readings    sensor_id,at,value,state     positions sensor_id,at,lat,lon,accuracy
    chats       session_id,at,thing_id       messages he typed; thing_id is the session's workspace
    visits      id,at,site                   pages he opened; site is the domain
    done        kind,source,source_key,at    did: a mail he sent, a task he ticked. A moment, so it accounts for no time
    exercise    source,source_id,start,end,sport     sport is Strava's own code, like Ride or WeightTraining
    told        id,start,end,todoist_id,kind what he said he was doing, already turned into a Todoist id; kind work or rest
Any of the last seven may be missing. Times are naive NZ time.

No free text goes in or comes out: ids, times, numbers and fixed codes only. A name appears solely beside its id, for people.
source_key is always the source's own id. A row without one, a sensor that isn't registered or a sport that isn't a code stops the run.

What gets in is what a PA would need to know: where he was, what he was working on, who he was in touch with, exercise
(when, how long, which sport), dinner, getting up and going to bed. Detail that only backs up one of those stays out.

A clue: {id, kind, thing_id, start, end, source, source_key}, plus on_foot on an outing, parent (the outing a stop belongs to),
lat and lon on a stop, sport on exercise, site on browsing.
"""
from __future__ import annotations

import argparse
import json
import math
import re
from collections import defaultdict
from datetime import datetime, timedelta
from pathlib import Path

M = lambda n: timedelta(minutes=n)
STOP = M(8)                           # this long in one spot is a stop
SPOT = 200                            # metres: positions this close together are one spot
WALKING = 2.5                         # metres a second: an outing whose fastest leg was slower than this was on foot
VAGUE = 150                           # metres: a position less accurate than this says nothing useful
CHAT_GAP, CHAT_TAIL = M(15), M(5)     # from one message to the next; after the last one
HOLDS = M(10)                         # a power reading stands until the next one, but no longer than this


def ts(s) -> datetime:
    return datetime.fromisoformat(s)


def metres(a, b) -> float:
    x = math.radians(b[1] - a[1]) * math.cos(math.radians((a[0] + b[0]) / 2))
    return 6371000 * math.hypot(x, math.radians(b[0] - a[0]))


class Facts:
    """One run's inputs, with every id checked."""

    def __init__(self, d: Path):
        def rows(name):
            p = d / f"{name}.json"
            return json.loads(p.read_text(encoding="utf-8")) if p.exists() else []
        self.things = {int(r["id"]): r for r in rows("things")}
        self.roles = {r["role"]: int(r["thing_id"]) for r in rows("roles")}
        self.areas = [(int(r["thing_id"]), (float(r["lat"]), float(r["lon"])), float(r["radius"])) for r in rows("place_areas")]
        self.sensors = {int(r["id"]): r for r in rows("sensors")}
        self.chats, self.done, self.visits, self.exercise, self.told = map(rows, ("chats", "done", "visits", "exercise", "told"))
        self.readings, self.positions = defaultdict(list), defaultdict(list)
        for name, into in (("readings", self.readings), ("positions", self.positions)):
            for r in rows(name):
                if int(r["sensor_id"]) not in self.sensors:
                    raise ValueError(f"{name}: sensor {r['sensor_id']} isn't registered")
                into[int(r["sensor_id"])].append(r)
        for r in self.done:
            if not r["source_key"] or r["at"][:10] in r["source_key"]:
                raise ValueError(f"done: a row at {r['at']} has no id from {r['source']}, only {r['source_key']!r}")
        for r in self.exercise:
            if not re.fullmatch(r"[A-Z][A-Za-z]+", r["sport"]):
                raise ValueError(f"exercise {r['source_id']}: {r['sport']!r} isn't a sport code")
        used = {int(s["thing_id"]) for s in self.sensors.values()} | {int(c["thing_id"]) for c in self.chats} | set(self.roles.values())
        if used - set(self.things):
            raise ValueError(f"no such thing: {sorted(used - set(self.things))}")
        if self.positions and self.roles.get("home") not in [a[0] for a in self.areas]:
            raise ValueError("the place with the role home has no area")

    def by_metric(self, metric):
        for i, s in self.sensors.items():
            if s["metric_id"] == metric:
                yield i, int(s["thing_id"]), sorted(self.readings[i], key=lambda r: r["at"])

    def located(self, day: str) -> bool:
        return any(p["at"].startswith(day) for i, ps in self.positions.items() for p in ps
                   if self.things[int(self.sensors[i]["thing_id"])]["kind"] == "phone")

    def place(self, spot) -> int | None:
        near = [(metres(spot, at), i) for i, at, radius in self.areas if metres(spot, at) <= radius]
        return min(near)[1] if near else None


def clue(kind, thing_id, a, b, source, key, **extra) -> dict:
    return {"kind": kind, "thing_id": thing_id, "start": a, "end": b, "source": source, "source_key": key, **extra}


def outings(f: Facts) -> list[dict]:
    """Each time his phone was away from home, and its stops. Only coordinates decide where he was."""
    home = f.roles.get("home")
    # Only the phone: the car reports its position late, sometimes from the last place it was.
    phone = sorted((ts(p["at"]), p["at"], (float(p["lat"]), float(p["lon"])), i) for i, ps in f.positions.items() for p in ps
                   if float(p["accuracy"] or 0) <= VAGUE and f.things[int(f.sensors[i]["thing_id"])]["kind"] == "phone")
    out, i = [], 0
    while i < len(phone):
        if f.place(phone[i][2]) == home:
            i += 1
            continue
        j = i
        while j + 1 < len(phone) and f.place(phone[j + 1][2]) != home:
            j += 1
        start, back = phone[i][0], phone[j + 1][0] if j + 1 < len(phone) else phone[j][0]
        first, i = i, j + 1
        if back - start < M(5):
            continue
        key = f"{phone[first][3]}/{phone[first][1]}"
        legs = phone[max(first - 1, 0):j + 2]
        pace = max((metres(p[2], q[2]) / (q[0] - p[0]).total_seconds() for p, q in zip(legs, legs[1:])
                    if metres(p[2], q[2]) >= 300 and q[0] - p[0] >= M(1)), default=0)
        out.append(clue("away", f.roles["me"], start, back, "home.positions", key, on_foot=pace <= WALKING))
        trail = [p for p in phone if start <= p[0] < back]
        k = 0
        while k < len(trail):
            e = k
            while e + 1 < len(trail) and metres(trail[k][2], trail[e + 1][2]) <= SPOT:
                e += 1
            until = trail[e + 1][0] if e + 1 < len(trail) else back
            if until - trail[k][0] >= STOP:
                last = trail[e]
                out.append(clue("stop", f.place(last[2]), trail[k][0], until, "home.positions", f"{last[3]}/{last[1]}",
                                parent=key, lat=last[2][0], lon=last[2][1]))
            k = e + 1
    return out


def chat_spells(f: Facts) -> list[dict]:
    """On one clock: each message holds his attention until the next, whichever session that's in."""
    out = []
    cs = sorted(f.chats, key=lambda c: c["at"])
    for c, nxt in zip(cs, cs[1:] + [None]):
        a, thing = ts(c["at"]), int(c["thing_id"])
        b = ts(nxt["at"]) if nxt and ts(nxt["at"]) - a <= CHAT_GAP else a + CHAT_TAIL
        if out and out[-1]["end"] == a and out[-1]["thing_id"] == thing:
            out[-1]["end"] = b
        elif b > a:
            out.append(clue("chat", thing, a, b, "ai_chats.messages", f"{c['session_id']}/{c['at']}"))
    return out


def browsing(f: Facts, chats) -> list[dict]:
    """Pages he opened, on the same clock as the chats, wherever no chat already accounts for the time."""
    out = []
    vs = sorted(f.visits, key=lambda v: v["at"])
    for v, nxt in zip(vs, vs[1:] + [None]):
        a = ts(v["at"])
        b = ts(nxt["at"]) if nxt and ts(nxt["at"]) - a <= CHAT_GAP else a + CHAT_TAIL
        for c in chats:
            if c["start"] <= a < c["end"]:
                a = c["end"]
            elif a < c["start"] < b:
                b = c["start"]
        if b <= a:
            continue
        if out and out[-1]["end"] == a and out[-1]["site"] == v["site"]:
            out[-1]["end"] = b
        else:
            out.append(clue("browsing", None, a, b, "collector.screen", v["id"], site=v["site"]))
    return out


def house(f: Facts) -> list[dict]:
    out = []
    for i, thing, rs in f.by_metric("watts"):
        run, above = None, float(f.sensors[i]["working_above"])
        for r, nxt in zip(rs, rs[1:] + [None]):
            if float(r["value"] or 0) <= above:
                continue
            at = ts(r["at"])
            until = min(ts(nxt["at"]) if nxt else at, at + HOLDS)
            if run and at - run["end"] <= M(15):
                run["end"] = until
            else:
                run = clue("cooker on", thing, at, until, "home.readings", f"{i}/{r['at']}")
                out.append(run)
        out = [c for c in out if c["end"] - c["start"] >= M(3)]          # a blip isn't cooking
    for i, thing, rs in f.by_metric("light"):
        out += [clue(f"light {r['state']}", thing, ts(r["at"]), ts(r["at"]), "home.readings", f"{i}/{r['at']}")
                for r in rs if r["state"] in ("on", "off")]
    return out


def collect(d: Path) -> tuple[list[dict], Facts]:
    f = Facts(d)
    chats = chat_spells(f)
    out = outings(f) + chats + browsing(f, chats) + house(f)
    out += [clue(r["kind"], None, ts(r["at"]), ts(r["at"]), r["source"], r["source_key"]) for r in f.done]
    out += [clue("exercise", None, ts(r["start"]), ts(r["end"]), r["source"], r["source_id"], sport=r["sport"]) for r in f.exercise]
    out += [clue("told", None, ts(r["start"]), ts(r["end"]), "told", str(r["id"]), todoist_id=r["todoist_id"], time_kind=r["kind"]) for r in f.told]
    out.sort(key=lambda c: (c["start"], c["source"], c["source_key"], c["kind"]))
    for n, c in enumerate(out, 1):
        c["id"] = n
    if len({(c["kind"], c["source"], c["source_key"]) for c in out}) != len(out):
        raise ValueError("two clues claim the same raw row")
    return out, f


def load(p: Path) -> list[dict]:
    return [{**c, "start": ts(c["start"]), "end": ts(c["end"])} for c in json.loads(p.read_text())]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    d = Path(ap.parse_args().dir)
    cs, f = collect(d)
    (d / "clues.json").write_text(json.dumps(cs, indent=1, default=lambda x: x.isoformat()))
    print(d / "clues.json")


if __name__ == "__main__":
    main()
