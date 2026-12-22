#!/usr/bin/env python3
"""Draft one day of Corrin's life from the evidence. Stdlib only.

    python3 timeline.py --dir RUN_DIR --day 2026-12-21 --wake 06:30 --bed 22:11

RUN_DIR holds what was collected, all in naive NZ time:
    chats.csv    at,tool,folder,session         messages he typed (ai_chats, minus those no person typed)
    activity.csv at,tool,folder,session         outgoing messages and optional site visits; may be missing
    seen.csv     at,address,zone                his phone's reports; zone is home, a zone's name, or not_home
    car.csv      at,km                          km his car drove in the few minutes from `at`
    events.csv   start,end,title,node_id,project_id    calendar events that really happened (never pqm blocks); may be missing
    told.csv     start,end,what,node_id,project_id,counts_as    what he said himself (table `told`), oldest first;
                 where two overlap the later one wins; may be missing
    known.csv    kind,pattern,name,node_id,project_id,counts_as  the `known` table: kind address or folder
and receives timeline.json: rows {start, end, what, node_id, project_id, counts_as, basis, certainty}, in order, never
overlapping, covering wake to bed.

One clock. Layers go on in this order, each covering the one below: nothing known, where he was, calendar, chats,
what he said.
So two hours at a client is two hours for them however little he typed, unless a chat shows he was on something else.
certainty: solid = measured; likely = follows from what's measured; unknown = no evidence, and it must stay that way
until he or some other source fills it. This only drafts: which project an unplaced row belongs to is for the reader.
"""
from __future__ import annotations

import argparse
import csv
import json
from datetime import datetime, timedelta
from pathlib import Path

GAP, TAIL = timedelta(minutes=15), timedelta(minutes=5)   # from one message to the next; after the last one
MOVING = timedelta(minutes=8)       # the phone reports about every 5 minutes on the move, and not at all when still
BRIDGE = timedelta(minutes=15)      # a pause this short between two stretches of the same thing is still that thing
HOME = {"home", "Otitori"}          # the Otitori zone is his own street


def ts(s: str) -> datetime:
    return datetime.fromisoformat(s)


def rows(p: Path) -> list[dict]:
    return list(csv.DictReader(open(p, encoding="utf-8"))) if p.exists() else []


def lookup(known, kind, text):
    hits = [k for k in known if k["kind"] == kind and k["pattern"].lower() in text.lower()]
    return max(hits, key=lambda k: len(k["pattern"]), default=None)


def row(start, end, what, basis, certainty, k=None, **extra):
    return {"start": start, "end": end, "what": what, "basis": basis, "certainty": certainty,
            "node_id": (k or {}).get("node_id") or None, "project_id": (k or {}).get("project_id") or None,
            "counts_as": (k or {}).get("counts_as") or "work", **extra}


def street(address: str) -> str:
    return address.replace("\n", ", ").split(",")[0].strip()


def whereabouts(seen, car, known) -> list[dict]:
    """Trips and stays away from home. Time at home is not evidence of doing anything, so it isn't a row."""
    pts = [(ts(p["at"]), p["address"], p["zone"] in HOME) for p in seen]
    out, i = [], 0
    while i < len(pts):
        if pts[i][2]:
            i += 1
            continue
        j = i                                       # i..j: one time away
        while j + 1 < len(pts) and not pts[j + 1][2]:
            j += 1
        back = pts[j + 1][0] if j + 1 < len(pts) else pts[j][0]
        away = pts[i:j + 1] + [(back, "", True)]
        legs, start = [], away[0][0]                # split it into trips and stays
        for a, b in zip(away, away[1:]):
            if b[0] - a[0] > MOVING:
                legs += [("trip", start, a[0], None), ("stay", a[0], b[0], a[1])]
                start = b[0]
        legs.append(("trip", start, back, None))
        stays = [(l, lookup(known, "address", l[3])) for l in legs if l[0] == "stay"]
        for n, (kind, a, b, addr) in enumerate(legs):
            if a >= b:
                continue
            if kind == "stay":
                k = lookup(known, "address", addr)
                out.append(row(a, b, f"At {k['name']}" if k else f"At or near {street(addr)}", f"phone: {street(addr)}",
                               "solid", k, place=street(addr)))
                continue
            # a trip is for where it leads; the trip home is for where he had been
            ahead = [s for s in stays if s[0][1] >= b] or stays[-1:]
            stay, k = ahead[0] if ahead else (None, None)
            to = "home" if n == len(legs) - 1 else (k["name"] if k else street(stay[3]) if stay else "somewhere")
            km = sum(float(c["km"]) for c in car if a - timedelta(minutes=6) <= ts(c["at"]) <= b + timedelta(minutes=6))
            out.append(row(a, b, (f"Drove to {to}" if km >= .3 else f"Went to {to}, not in his car"),
                           f"phone, car {km:.1f} km" if km >= .3 else "phone; the car didn't move", "solid", k))
        i = j + 1
    return out


def chat_rows(chats, known) -> list[dict]:
    out = []
    cs = sorted(chats, key=lambda c: c["at"])
    for c, nxt in zip(cs, cs[1:] + [None]):
        a = ts(c["at"])
        b = ts(nxt["at"]) if nxt and ts(nxt["at"]) - a <= GAP else a + TAIL
        k = lookup(known, "folder", c["folder"])
        folder = c["folder"].replace("\\", "/").rstrip("/").split("/")[-1]
        if a == b:
            continue
        out.append(row(a, b, k["name"] if k else f"{c['tool']} in {folder}", f"{c['tool']}: {folder}", "solid", k, session=c["session"]))
    return out


def overlay(base, top):
    """`top` covers `base` where they overlap."""
    out = []
    for r in base:
        pieces = [(r["start"], r["end"])]
        for t in top:
            nxt = []
            for a, b in pieces:
                if t["end"] <= a or t["start"] >= b:
                    nxt.append((a, b))
                else:
                    nxt += [x for x in ((a, t["start"]), (t["end"], b)) if x[0] < x[1]]
            pieces = nxt
        out += [{**r, "start": a, "end": b} for a, b in pieces]
    return sorted(out + top, key=lambda r: r["start"])


def same(a, b):
    if a["certainty"] != b["certainty"]:
        return False
    trip = any(r["what"].startswith(("Drove", "Went")) for r in (a, b))
    return a["what"] == b["what"] or bool(not trip and a["node_id"] and a["node_id"] == b["node_id"])


def tidy(rs):
    """Join neighbours that are the same thing, and short pauses inside one thing."""
    out = []
    for r in rs:
        p = out[-1] if out else None
        if p and same(p, r):
            p["end"] = r["end"]
            p["basis"] = "; ".join(dict.fromkeys((p["basis"] + "; " + r["basis"]).split("; ")))
        elif (p and len(out) > 1 and p["certainty"] == "unknown" and p["end"] - p["start"] <= BRIDGE
              and out[-2]["node_id"] and out[-2]["node_id"] == r["node_id"] and same(out[-2], r)):
            out.pop()
            out[-1]["end"] = r["end"]
        else:
            out.append(dict(r))
    return out


def activity_rows(activity, known):
    """Two neighbouring actions in one conversation or site bound a possible session."""
    ordered = sorted(activity, key=lambda a: ts(a["at"]))
    for a, b in zip(ordered, ordered[1:]):
        start, end = ts(a["at"]), ts(b["at"])
        if (a["tool"], a["session"]) != (b["tool"], b["session"]) or not start < end <= start + timedelta(minutes=5):
            continue
        k = lookup(known, "folder", a["folder"])
        label = k["name"] if k else a["folder"]
        yield row(start, end, label, a["tool"] + " activity", "likely", k)


def draft(wake, bed, chats=(), seen=(), car=(), events=(), known=(), told=(), activity=()):
    clip = lambda rs: [{**r, "start": max(r["start"], wake), "end": min(r["end"], bed)} for r in rs
                       if r["end"] > wake and r["start"] < bed]
    where = whereabouts(list(seen), list(car), list(known))
    base = [row(wake, bed, "Unknown", "", "unknown")]
    ev = [row(ts(e["start"]), ts(e["end"]), e["title"], "calendar", "likely", e) for e in events]
    talk = chat_rows(list(chats), list(known))
    for c in talk:  # a chat nobody can place, during a stay that can be: it's about the stay
        if not c["node_id"]:
            s = next((w for w in where if w["node_id"] and w["start"] <= c["start"] < w["end"]), None)
            if s:
                c.update(what=s["what"], node_id=s["node_id"], project_id=s["project_id"], counts_as=s["counts_as"])
    said = [row(ts(r["start"]), ts(r["end"]), r["what"], "he said", "told", r) for r in told]
    for layer in (activity_rows(activity, known), where, ev, talk, *([s] for s in said)):
        base = overlay(base, clip(layer))
    return tidy(base)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--day", required=True)
    ap.add_argument("--wake", required=True)
    ap.add_argument("--bed", required=True)
    a = ap.parse_args()
    d = Path(a.dir)
    at = lambda hm: ts(f"{a.day}T{hm}")
    on = lambda n, col="at": [r for r in rows(d / n) if r[col].startswith(a.day)]
    out = draft(at(a.wake), at(a.bed), on("chats.csv"), on("seen.csv"), on("car.csv"), on("events.csv", "start"), rows(d / "known.csv"),
                on("told.csv", "start"), on("activity.csv"))
    (d / "timeline.json").write_text(json.dumps(out, indent=1, default=lambda x: x.isoformat()))
    for r in out:
        print(f"{r['start']:%H:%M}-{r['end']:%H:%M} {(r['end'] - r['start']).seconds // 60:>4}  {r['certainty']:7} {r['what']}"
              f"{'' if r['node_id'] or r['certainty'] == 'unknown' else '  [no project]'}   ({r['basis']})")
    for name in ("chats.csv", "seen.csv", "car.csv"):
        if not on(name):
            print(f"WARNING: nothing in {name} for {a.day}. Has that collector stopped?")


if __name__ == "__main__":
    main()
