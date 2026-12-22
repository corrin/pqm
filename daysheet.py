#!/usr/bin/env python3
"""Node 2 of the pipeline: one day's clues in, one readable day out. Says what he did, never which project it's for.

    python3 daysheet.py --dir RUN_DIR --day 2026-12-20      reads clues.json, writes sheet-2026-12-20.json
    [--off 2026-12-20]  days he isn't at work, besides weekends

A block: {start, end, kind, place_id, label, evidence}
  kind      away, computer, dinner, exercise, getting up, at home, told
  label     what to call exercise, or what he said; free text to read
  evidence  {clue id: minutes of the block it accounts for}; 0 for something that only happened during it
This node alone decides what he did, so a block is one answer and never carries a doubt. What it can't settle from the clues
goes in "questions", for the evening message to ask; until he answers, the block says the part that is certain ("at home").
Time per workspace is evidence joined to its clue's thing_id. Blocks run from getting up to bed, never overlap, and none
is shorter than SHORT. Words are made in show(), from ids, and nothing reads them back.
"""
from __future__ import annotations

import argparse
import json
from collections import defaultdict
from datetime import datetime, timedelta
from pathlib import Path

from clues import Facts, M, load

SHORT = M(15)            # nothing shorter gets a block of its own
SPELL = M(25)            # a pause this long at the computer is still the same sitting
UP, BED = "05:50", "22:00"   # his usual times, when nothing shows them
ASK = M(45)              # shorter stretches at home aren't worth a question
EVENING = ("16:30", "21:00")  # a cooker on between these is dinner


def block(a, b, kind, evidence=None, place_id=None, label=None) -> dict:
    return {"start": a, "end": b, "kind": kind, "place_id": place_id, "label": label, "evidence": dict(evidence or {})}


def mins(a, b) -> float:
    return (b - a).total_seconds() / 60


def overlap(a, b, c, d) -> timedelta:
    return max(timedelta(0), min(b, d) - max(a, c))


class Day:
    def __init__(self, day: str, clues: list[dict], off=False):
        self.day = day
        self.cs = [c for c in clues if c["start"].date().isoformat() == day]
        self.off = off or datetime.fromisoformat(day).weekday() >= 5
        self.lo, self.hi = self.at(EVENING[0]), self.at(EVENING[1])

    def at(self, hm) -> datetime:
        return datetime.fromisoformat(f"{self.day}T{hm}")

    def of(self, *kinds):
        return [c for c in self.cs if c["kind"] in kinds]

    def during(self, a, b) -> dict:
        """What happened in a block without being the block."""
        return {c["id"]: 0 for c in self.of("did", "cooker on")
                if (a <= c["start"] < b if c["start"] == c["end"] else overlap(a, b, c["start"], c["end"]) > M(5))}

    def bounds(self):
        """Getting up and going to bed, with the clue for each; None when it's only his usual time."""
        his = self.of("away", "chat", "did", "exercise", "light on", "light off")
        first = min([c for c in his if c["start"] >= self.at("04:00")], key=lambda c: c["start"], default=None)
        last = max(his, key=lambda c: c["end"], default=None)
        on = next((c for c in self.of("light on") if self.at("04:00") <= c["start"] <= self.at("09:30")), None)
        if on:
            up = min(on, first, key=lambda c: c["start"])
        elif first and (self.off or first["start"] < self.at(UP)):
            up = first                 # no usual time on a day off: the day starts when something shows him
        else:
            up = None
        off = next((c for c in reversed(self.of("light off")) if c["start"] >= self.at("20:30")), None)
        t_up = up["start"] if up else self.at("08:00" if self.off else UP)
        bed, t_bed = off, off["start"] if off else self.at(BED)
        if last and last["end"] > t_bed:
            bed, t_bed = last, last["end"]
        return t_up, t_bed, up, bed

    def outing(self, o) -> dict:
        """One time away from home is one block, however many legs and stops it had. It's named by where he was longest."""
        mine = [c for c in self.of("stop") if c["parent"] == o["source_key"]]
        at_place = defaultdict(float)
        for s in mine:
            at_place[s["thing_id"]] += mins(s["start"], s["end"])
        ev = {o["id"]: mins(o["start"], o["end"]), **{c["id"]: 0 for c in mine}, 
              **{c["id"]: 0 for c in self.of("did") if o["start"] <= c["start"] < o["end"]}}
        ev.update({c["id"]: 0 for c in self.of("chat", "exercise") if overlap(o["start"], o["end"], c["start"], c["end"])})
        place = max(at_place, key=at_place.get, default=None)
        sport = [c for c in self.of("exercise") if overlap(o["start"], o["end"], c["start"], c["end"]) * 2 >= o["end"] - o["start"]]
        if sport or (o.get("on_foot") and place is None):
            return block(o["start"], o["end"], "exercise", ev, place, sport[0]["label"] if sport else "walk")
        return block(o["start"], o["end"], "away", ev, place)

    def sittings(self, a, b) -> list[dict]:
        """Time at the computer between a and b: whole sittings, whichever workspaces they moved between."""
        out = []
        for c in self.of("chat"):
            s, e = max(c["start"], a), min(c["end"], b)
            if e <= s:
                continue
            if not out or s - out[-1]["end"] > SPELL:
                out.append(block(s, e, "computer"))
            out[-1]["evidence"][c["id"]] = mins(s, e)
            out[-1]["end"] = max(e, out[-1]["end"])
        return out

    def at_home(self, a, b) -> list[dict]:
        every = self.sittings(a, b)
        long = [s for s in every if s["end"] - s["start"] >= SHORT]
        dinner, out, t = self.dinner(), [], a
        for s in long + [None]:
            end = s["start"] if s else b
            if end > t:
                out += self.gap(t, end, dinner)
            if s:
                s["evidence"].update({k: v for k, v in self.during(s["start"], s["end"]).items() if k not in s["evidence"]})
                out.append(s)
                t = s["end"]
        for x in every:  # a few messages in the middle of something else
            if x["end"] - x["start"] < SHORT:
                host = max(out, key=lambda r: overlap(r["start"], r["end"], x["start"], x["end"]))
                host["evidence"].update({k: 0 for k in x["evidence"]})
        return out

    def dinner(self) -> list[tuple]:
        """When he had dinner: the gap in his evening that holds the end of the cooking, or comes just after it.

        Cooking that began before he was home, or while he was at the computer, was someone else's; eating it wasn't."""
        heat = [c for c in self.of("cooker on") if self.lo <= c["start"] <= self.hi]
        if not heat:
            return []
        busy = [(c["start"], c["end"]) for c in self.of("away")]
        busy = sorted(busy + [(s["start"], s["end"]) for s in self.sittings(self.lo, self.hi) if s["end"] - s["start"] >= SHORT])
        gaps, t = [], self.lo
        for s, e in busy + [(self.hi + M(30),) * 2]:
            if s - t >= SHORT:
                gaps.append((t, s))
            t = max(t, e)
        done = max(c["end"] for c in heat)
        g = next((g for g in gaps if g[0] <= done + M(45) and g[1] >= done + M(10)), None)
        if not g:  # the oven stayed on into something else: take the gap with most of the cooking in it
            inside = lambda g: sum((overlap(*g, c["start"], c["end"]) for c in heat), timedelta(0))
            g = max(gaps, key=inside, default=None)
            if not g or not inside(g):
                return []
        mine = [c for c in heat if g[0] - M(5) <= c["start"] < g[1]]
        start = min(c["start"] for c in mine) if mine else g[0]
        # it starts when the cooker does; how long they ate for is a guess
        return [(start, min(g[1], max(min(done, g[1]), start) + M(35)), "dinner", None, mine or heat)]

    def gap(self, a, b, dinner) -> list[dict]:
        """A stretch at home with no computer: whatever is known of it, and the rest is time at home."""
        known = dinner + [(c["start"], c["end"], "exercise", c["label"], [c]) for c in self.of("exercise")]
        out, t = [], a
        for s, e, kind, label, why in sorted(known, key=lambda k: k[0]):
            s, e = max(t, s), min(b, e)
            if e - s < SHORT:
                continue
            s = t if s - t < SHORT else s
            e = b if b - e < SHORT else e
            if s > t:
                out.append(block(t, s, "at home", self.during(t, s)))
            out.append(block(s, e, kind, {**self.during(s, e), **{c["id"]: mins(s, e) / len(why) for c in why}}, label=label))
            t = e
        if b > t:
            out.append(block(t, b, "at home", self.during(t, b)))
        return out

    def questions(self, blocks) -> list[dict]:
        """What only he can settle, longest first."""
        out = [{"kind": "doing", "start": b["start"], "end": b["end"]} for b in blocks if b["kind"] == "at home" and b["end"] - b["start"] >= ASK]
        for b in blocks:
            if b["kind"] == "away" and b["place_id"] is None:
                spots = [c for c in self.of("stop") if c["id"] in b["evidence"]]
                s = max(spots, key=lambda c: c["end"] - c["start"], default=None)
                if s:
                    out.append({"kind": "place", "start": s["start"], "end": s["end"], "lat": s["lat"], "lon": s["lon"]})
        return sorted(out, key=lambda q: q["start"] - q["end"])

    def sheet(self) -> tuple[list[dict], dict]:
        up, bed, up_clue, bed_clue = self.bounds()
        out, t = [], up
        for o in self.of("away") + [None]:
            end = min(o["start"], bed) if o else bed
            if end > t:
                out += self.at_home(t, end)
            if o:
                out.append(self.outing(o))
                t = o["end"]
        out = merge_short(out)
        if out[0]["kind"] == "at home" and out[0]["end"] - out[0]["start"] <= M(100):
            out[0]["kind"] = "getting up"
        for c in self.of("told"):  # his word beats every clue
            out = [p for r in out for p in cut(r, c["start"], c["end"])]
            out.append(block(c["start"], c["end"], "told", {c["id"]: mins(c["start"], c["end"])}, c["thing_id"], c["label"]))
            out.sort(key=lambda r: r["start"])
        return out, {"up": up, "bed": bed, "up_clue": up_clue and up_clue["id"], "bed_clue": bed_clue and bed_clue["id"]}


def merge_short(bs) -> list[dict]:
    """A sliver joins its neighbour, unless he was out."""
    i = 0
    while len(bs) > 1 and i < len(bs):
        x = bs[i]
        if x["end"] - x["start"] >= SHORT or x["kind"] in ("away", "exercise"):
            i += 1
            continue
        near = [j for j in (i - 1, i + 1) if 0 <= j < len(bs) and bs[j]["kind"] != "away"] or [max(i - 1, 0)]
        j = max(near, key=lambda j: (bs[j]["kind"] != "at home", bs[j]["end"] - bs[j]["start"]))
        bs[j]["start"], bs[j]["end"] = min(bs[j]["start"], x["start"]), max(bs[j]["end"], x["end"])
        bs[j]["evidence"] = {**x["evidence"], **bs[j]["evidence"]}
        del bs[i]
        i = 0
    return bs


def cut(r, a, b) -> list[dict]:
    if r["end"] <= a or r["start"] >= b:
        return [r]
    whole = mins(r["start"], r["end"])
    return [{**r, "start": s, "end": e, "evidence": {k: v * mins(s, e) / whole for k, v in r["evidence"].items()}}
            for s, e in ((r["start"], a), (b, r["end"])) if e > s]


def minutes_by_thing(b, by_id) -> dict:
    """A computer block's time per workspace, short pauses shared out, so it adds up to the block."""
    got = defaultdict(float)
    for i, m in b["evidence"].items():
        if by_id[i]["kind"] == "chat":
            got[by_id[i]["thing_id"]] += m
    total = sum(got.values())
    return {t: m * mins(b["start"], b["end"]) / total for t, m in sorted(got.items(), key=lambda x: -x[1])} if total else {}


WORDS = {"computer": "At the computer", "dinner": "Dinner", "getting up": "Getting up, breakfast", "at home": "At home"}


def show(day, bs, ends, clues, things) -> str:
    by_id, name = {c["id"]: c for c in clues}, lambda i: things[i]["name"]
    span = lambda c: f"{c['start']:%H:%M}" + (f"-{c['end']:%H:%M}" if c["end"] > c["start"] else "")
    how = lambda i, t: f"{t:%H:%M}, " + (f"clue {i}, {by_id[i]['kind']}" if i else "his usual time, not measured")
    lines = [f"== {datetime.fromisoformat(day):%A %-d %B}   up {how(ends['up_clue'], ends['up'])}; bed {how(ends['bed_clue'], ends['bed'])}"]
    for b in bs:
        ev = [by_id[i] for i in sorted(b["evidence"], key=lambda i: by_id[i]["start"])]
        shares = minutes_by_thing(b, by_id) if b["kind"] == "computer" else {}
        what = WORDS.get(b["kind"]) or (b["label"] or "").capitalize()
        if b["kind"] == "away":
            what = "Out: " + name(b["place_id"]) if b["place_id"] else "Out"
        lines.append(f"{b['start']:%H:%M}-{b['end']:%H:%M} {mins(b['start'], b['end']):>4.0f}  {what}"
                     + (": " + ", ".join(f"{name(t)} {m:.0f} min" for t, m in shares.items() if m >= 1) if shares else ""))
        notes = [f"{name(c['thing_id'])} {span(c)}" for c in ev if c["kind"] == "stop" and c["thing_id"]]
        notes += [f"{name(c['thing_id'])} {span(c)}" for c in ev if c["kind"] == "cooker on"]
        notes += [f"{span(c)} {c['label']}" for c in ev if c["kind"] in ("did", "exercise") and c["kind"] != b["kind"]]
        if notes:
            lines.append(f"{'':19}{'; '.join(notes)}")
    return "\n".join(lines)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--day", required=True, action="append")
    ap.add_argument("--off", action="append", default=[])
    a = ap.parse_args()
    d = Path(a.dir)
    facts = Facts(d)
    cs, things = load(d / "clues.json"), facts.things
    for day in a.day:
        if not facts.located(day):
            raise SystemExit(f"{day}: no position from his phone, so there is no saying where he was. Fix the collector; no sheet written.")
        sheet = Day(day, cs, day in a.off)
        bs, ends = sheet.sheet()
        qs = sheet.questions(bs)
        (d / f"sheet-{day}.json").write_text(json.dumps({"blocks": bs, "ends": ends, "questions": qs}, indent=1, default=lambda x: x.isoformat()))
        print(show(day, bs, ends, cs, things))
        print("   to ask him:", "; ".join(f"{q['kind']} {q['start']:%H:%M}-{q['end']:%H:%M}" for q in qs) or "nothing", "\n")


if __name__ == "__main__":
    main()
