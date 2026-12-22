#!/usr/bin/env python3
"""Node 2 of the pipeline: one day's clues in, one readable day out. Says what he did, never which project it's for.

    python3 daysheet.py --dir RUN_DIR --day 2026-12-20      reads clues.json, writes sheet-2026-12-20.json
    [--off 2026-12-20]  days he isn't at work, besides weekends     places.csv: pattern,name (what an address is)

A block: {start, end, doing, sure, using, clues}
  doing   plain words
  sure    solid (measured), likely (follows from the clues), told (he said so), unknown
  using   for time at the computer: {folder: minutes}, adding up to the block
  clues   what it rests on, and what else was going on. A mail sent or a washing machine is a line here, not a block.
Blocks cover the day from getting up to bed, never overlap, and none is shorter than SHORT. If it reads like a log
rather than a day someone could recognise, this is the file to fix.
"""
from __future__ import annotations

import argparse
import json
import re
from collections import defaultdict
from datetime import datetime, timedelta
from pathlib import Path

from clues import M, load, rows

SHORT = M(15)            # nothing shorter gets a block of its own
SPELL = M(25)            # a pause this long at the computer is still the same sitting
UP, BED = "05:50", "22:00"   # his usual times, when nothing shows them
EVENING = ("16:30", "21:00")  # a hob or oven on between these is dinner


def block(a, b, doing, sure, clues=(), using=None) -> dict:
    return {"start": a, "end": b, "doing": doing, "sure": sure, "using": using or {}, "clues": list(clues)}


def mins(a, b) -> int:
    return round((b - a).total_seconds() / 60)


def overlap(a, b, c, d):
    return max(timedelta(0), min(b, d) - max(a, c))


NEXT_DOOR = 12           # house numbers this close on one street are the same place: the phone is often a few doors out


def place(address: str, places) -> str:
    """What a place is called. Only the address decides, never the day: the office on a Saturday is still the office."""
    exact = next((p["name"] for p in places if p["pattern"].lower() in address.lower()), None)
    if exact:
        return exact
    number = lambda s: re.match(r"(\d+)\S*\s+(.+)", s.strip().lower())
    here = number(address)
    for p in places:
        there = number(p["pattern"])
        if here and there and here[2] == there[2] and abs(int(here[1]) - int(there[1])) <= NEXT_DOOR:
            return p["name"]
    return address


def same_place(stops, places) -> list[dict]:
    """Name the stops, and join ones in a row that are the same place."""
    out = []
    for s in stops:
        name = place(s["at"], places)
        if out and out[-1]["name"] == name:
            out[-1]["end"] = s["end"]
        else:
            out.append({**s, "name": name})
    return out


def bounds(day, cs, off):
    """Getting up and going to bed, and how each is known."""
    at = lambda hm: datetime.fromisoformat(f"{day}T{hm}")
    his = [c for c in cs if c["who"] == "him" and c["source"] != "he said"]
    first = min([c["start"] for c in his if c["start"] >= at("04:00")], default=None)
    last = max([c["end"] for c in his], default=None)
    on = next((c["start"] for c in cs if c["what"] == "bedroom light on" and at("04:00") <= c["start"] <= at("09:30")), None)
    if on:
        up, how_up = min(on, first or on), "bedroom light"
    elif off:                      # no usual time on a day off: the day starts when something shows him
        up, how_up = first or at("08:00"), "the first sign of him"
    else:
        up, how_up = min(at(UP), first or at(UP)), "his usual time, not measured"
    off = next((c["start"] for c in reversed(cs) if c["what"] == "bedroom light off" and c["start"] >= at("20:30")), None)
    bed, how_bed = (off, "bedroom light") if off else (at(BED), "his usual time, not measured")
    if last and last > bed:
        bed, how_bed = last, "the last thing he did"
    return up, bed, how_up, how_bed


def outing(o, cs, places) -> dict:
    """One time away from home is one block, however many legs and stops it had."""
    inside = lambda c: overlap(o["start"], o["end"], c["start"], c["end"]) > timedelta(0) or o["start"] <= c["start"] < o["end"]
    stops = same_place(o["stops"], places)
    main = max(stops, key=lambda s: s["end"] - s["start"], default=None)
    away = mins(o["start"], o["end"])
    there = sum(mins(s["start"], s["end"]) for s in stops)
    walked = sum(c["steps"] for c in cs if c["source"] == "steps" and overlap(o["start"], o["end"], c["start"], c["end"]) > M(3))
    name = main["name"] if main else "nearby"
    doing = ("Out walking: " if walked >= 20 * away and name == (main or {}).get("at") else "Out: ") + name
    notes = [f"{s['name']} {s['start']:%H:%M}-{s['end']:%H:%M}" for s in stops]
    notes.append(f"drove {o['km']:g} km, {away - there} min of it travelling" if o["km"] >= .5 else "on foot, or in someone else's car")
    if walked:
        notes.append(f"{walked} steps")
    using = defaultdict(float)
    for c in cs:
        if c["source"] == "ai chat" and inside(c):
            using[c["what"]] += overlap(o["start"], o["end"], c["start"], c["end"]).total_seconds() / 60
    if using:
        notes.append("also at the computer: " + share(using))
    return {**block(o["start"], o["end"], doing, "solid", notes + points([c for c in cs if c["who"] == "him"], o["start"], o["end"])),
            "place": name if main else None, "also": {k: round(v) for k, v in using.items() if v >= 1}}


def share(using) -> str:
    return ", ".join(f"{k} {round(v)} min" for k, v in sorted(using.items(), key=lambda x: -x[1]) if v >= 1)


def points(cs, a, b) -> list[str]:
    """Things that happened during a block without being the block."""
    out = []
    for c in cs:
        if c["source"] in ("mail", "todoist", "receipt") and c["start"] == c["end"] and a <= c["start"] < b:
            out.append(f"{c['start']:%H:%M} {c['what']}")
        elif c["who"] == "home" and (overlap(a, b, c["start"], c["end"]) > M(5) or a <= c["start"] < b):
            out.append(f"{c['what']} {c['start']:%H:%M}" + (f"-{c['end']:%H:%M}" if c["end"] > c["start"] else ""))
    return out


def sittings(cs, a, b) -> list[dict]:
    """Time at the computer between a and b: whole sittings, with minutes per folder inside them."""
    chats = [c for c in cs if c["source"] == "ai chat" and overlap(a, b, c["start"], c["end"]) > timedelta(0)]
    out = []
    for c in chats:
        s, e = max(c["start"], a), min(c["end"], b)
        if not out or s - out[-1]["end"] > SPELL:
            out.append(block(s, e, "", "solid"))
            out[-1]["using"] = defaultdict(float)
        out[-1]["using"][c["what"]] += (e - s).total_seconds() / 60
        out[-1]["end"] = max(e, out[-1]["end"])
    for s in out:
        real = sum(s["using"].values())
        k = mins(s["start"], s["end"]) / real if real else 1       # short pauses belong to the sitting
        s["using"] = {f: round(v * k) for f, v in sorted(s["using"].items(), key=lambda x: -x[1])}
        s["doing"] = "At the computer: " + next(iter(s["using"]))
    return out


def at_home(cs, a, b) -> list[dict]:
    """What the clues say about a stretch at home."""
    day = a.date().isoformat()
    lo, hi = (datetime.fromisoformat(f"{day}T{x}") for x in EVENING)
    sat = [s for s in sittings(cs, a, b) if s["end"] - s["start"] >= SHORT]
    brief = [s for s in sittings(cs, a, b) if s["end"] - s["start"] < SHORT]
    heat = [c for c in cs if c["what"] in ("hob", "oven") and lo <= c["start"] <= hi]
    dinner = dinner_time(cs, heat, day) if heat else []
    out, t = [], a
    for s in sat + [None]:
        end = s["start"] if s else b
        if end > t:
            out += gap(cs, t, end, dinner)
        if s:
            out.append({**s, "clues": points(cs, s["start"], s["end"])})
            t = s["end"]
    for x in brief:  # a few messages in the middle of something else
        host = max(out, key=lambda r: overlap(r["start"], r["end"], x["start"], x["end"]))
        host["clues"].append(f"{x['start']:%H:%M} briefly at the computer: {share(x['using']) or next(iter(x['using']))}")
        host.setdefault("also", {}).update({k: v for k, v in x["using"].items() if v >= 1})
    return out


def dinner_time(cs, heat, day) -> list[tuple]:
    """When he had dinner: the gap in his evening that holds the end of the cooking, or comes just after it.

    Cooking that began before he was home, or while he was at the computer, was someone else's; eating it wasn't."""
    evening = [datetime.fromisoformat(f"{day}T{x}") for x in EVENING]
    busy = [(c["start"], c["end"]) for c in cs if c["source"] == "phone"]
    busy = sorted(busy + [(s["start"], s["end"]) for s in sittings(cs, *evening) if s["end"] - s["start"] >= SHORT])
    gaps, t = [], evening[0]
    for s, e in busy + [(evening[1] + M(30),) * 2]:
        if s - t >= SHORT:
            gaps.append((t, s))
        t = max(t, e)
    # the dishwasher going on means dinner is over, so an oven still going by then is doing something else
    washed = next((c["start"] for c in cs if c["what"] == "dishwasher started" and c["start"] > heat[0]["end"]), None)
    ended = [c["end"] for c in heat]
    done = max([e for e in ended if not washed or e <= washed] or ended)
    after = [g for g in gaps if g[0] <= done + M(45) and g[1] >= done + M(10)]
    if after:
        g = after[0]
    else:  # the oven stayed on into something else: take the gap with most of the cooking in it
        g = max(gaps, key=lambda g: sum((overlap(*g, c["start"], c["end"]) for c in heat), timedelta(0)), default=None)
        if not g or not any(overlap(*g, c["start"], c["end"]) for c in heat):
            return []
    mine = [c["start"] for c in heat if g[0] - M(5) <= c["start"] < g[1]]
    start = min(mine) if mine else g[0]
    off = min(done, g[1])
    ate = min(g[1], max(off, start) + M(35))
    if mine and off - start >= SHORT:   # the hob's times are measured; how long they ate is a guess
        return [(start, off, "Cooking dinner", "solid")] + ([(off, ate, "Dinner", "likely")] if ate - off >= SHORT else [])
    return [(start, ate, "Dinner", "likely")]


def gap(cs, a, b, dinner) -> list[dict]:
    """A stretch at home with no computer: whatever is known of it, and the rest left unknown."""
    known = [(s, e, what, sure, []) for s, e, what, sure in dinner]
    known += [(c["start"], c["end"], c["what"], "likely", ["time approximate"]) for c in cs if c["source"] == "strava" and c["end"] > c["start"]]
    out, t = [], a
    for s, e, what, sure, why in sorted(known):
        s, e = max(t, s), min(b, e)
        if e - s < SHORT:
            continue
        if s - t < SHORT:
            s = t
        if b - e < SHORT:
            e = b
        if s > t:
            out.append(block(t, s, "At home", "unknown", points(cs, t, s)))
        out.append(block(s, e, what, sure, why + points(cs, s, e)))
        t = e
    if b > t:
        out.append(block(t, b, "At home", "unknown", points(cs, t, b)))
    return out


def merge_short(bs) -> list[dict]:
    """A sliver joins its neighbour, unless he said it or he was out."""
    i = 0
    while len(bs) > 1 and i < len(bs):
        x = bs[i]
        if x["end"] - x["start"] >= SHORT or x["sure"] == "told" or x["doing"].startswith("Out"):
            i += 1
            continue
        near = [j for j in (i - 1, i + 1) if 0 <= j < len(bs) and not bs[j]["doing"].startswith("Out")] or [max(i - 1, 0)]
        j = max(near, key=lambda j: (bs[j]["sure"] != "unknown", bs[j]["end"] - bs[j]["start"]))
        bs[j]["start"], bs[j]["end"] = min(bs[j]["start"], x["start"]), max(bs[j]["end"], x["end"])
        bs[j]["clues"] += [c for c in x["clues"] if c not in bs[j]["clues"]]
        if bs[j]["using"]:
            first = next(iter(bs[j]["using"]))
            bs[j]["using"][first] += mins(x["start"], x["end"])
        del bs[i]
        i = 0
    return bs


def sheet(day: str, all_clues: list[dict], places=(), off=False) -> list[dict]:
    cs = [c for c in all_clues if c["start"].date().isoformat() == day]
    up, bed, how_up, how_bed = bounds(day, cs, off or datetime.fromisoformat(day).weekday() >= 5)
    outs = [outing(c, cs, places) for c in cs if c["source"] == "phone"]
    out, t = [], up
    for o in outs + [None]:
        end = min(o["start"], bed) if o else bed
        if end > t:
            out += at_home(cs, t, end)
        if o:
            out.append(o)
            t = o["end"]
    out = merge_short(out)
    first = out[0]
    if first["doing"] == "At home" and first["end"] - first["start"] <= M(100):
        first.update(doing="Getting up, breakfast", sure="likely")
    first["clues"].insert(0, f"up at {up:%H:%M}: {how_up}")
    out[-1]["clues"].append(f"bed at {bed:%H:%M}: {how_bed}")
    for c in cs:  # his word beats every clue
        if c["source"] == "he said":
            out = [p for r in out for p in cut(r, c["start"], c["end"])]
            out.append(block(c["start"], c["end"], c["what"], "told", ["he said so"]))
            out.sort(key=lambda r: r["start"])
    return out


def cut(r, a, b) -> list[dict]:
    if r["end"] <= a or r["start"] >= b:
        return [r]
    whole = mins(r["start"], r["end"]) or 1
    return [{**r, "start": s, "end": e, "using": {k: round(v * mins(s, e) / whole) for k, v in r["using"].items()}}
            for s, e in ((r["start"], a), (b, r["end"])) if e > s]


def show(day, bs) -> str:
    lines = [f"== {datetime.fromisoformat(day):%A %-d %B}"]
    for b in bs:
        lines.append(f"{b['start']:%H:%M}-{b['end']:%H:%M} {mins(b['start'], b['end']):>4}  {b['sure']:7} {b['doing']}")
        if len(b["using"]) > 1:
            lines.append(f"{'':27}{share(b['using'])}")
        if b["clues"]:
            lines.append(f"{'':27}{'; '.join(b['clues'])}")
    return "\n".join(lines)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--day", required=True, action="append")
    ap.add_argument("--off", action="append", default=[])
    a = ap.parse_args()
    places = rows(Path(a.dir), "places.csv")
    cs = load(Path(a.dir) / "clues.json")
    for day in a.day:
        bs = sheet(day, cs, places, day in a.off)
        (Path(a.dir) / f"sheet-{day}.json").write_text(json.dumps(bs, indent=1, default=lambda x: x.isoformat()))
        print(show(day, bs), "\n")


if __name__ == "__main__":
    main()
