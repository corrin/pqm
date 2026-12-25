#!/usr/bin/env python3
"""Builds one day from start to finish: the four steps in order, each still writing its own file to look at.

    python3 day.py --dir RUN_DIR --day 2026-12-21 [--off]

Reads input.json (`select day_input(day)`, saved as it comes), tasks.tsv and projects.tsv (the planner's own inputs), and, when there
are any, done.json (clues.py). Writes saved.json, for `select save_day(...)`.
--off: he isn't at work that day. Weekends are known.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from datetime import datetime, timedelta

from daily_report import render
from purpose_report import render_purposes
from reconstruct import contextualize, reconstruct
from assign import assign
from balance import balance
from clues import collect, load
from daysheet import Day, written
from pqm_planner import DEFAULT_CONFIG, SCORE_RE, load_tree
from pqm_profile import PROFILE

DAY_JOB = PROFILE.get("todoist", {}).get("day_job", "day_job")
PERSONAL = PROFILE.get("todoist", {}).get("personal", "personal")


def tree(d: Path) -> dict:
    nodes = [{"id": i.removeprefix("p:"), "parent_id": None if n.parent == "root" else n.parent.removeprefix("p:"),
              "name": SCORE_RE.sub("", n.title).lstrip("* "), "target": n.target, "ongoing": "ongoing" in n.labels} for i, n in load_tree(d).items()]
    have = {n["id"] for n in nodes}
    for p in sorted({n["parent_id"] for n in nodes} - have - {None}):       # a project with no target isn't in projects.tsv
        nodes.append({"id": p, "parent_id": None, "name": p, "target": None, "ongoing": False})
    return {"rest_id": DEFAULT_CONFIG["rest_branch"], "day_job_id": DAY_JOB, "offline_id": PERSONAL, "nodes": nodes}


def build(d: Path, day: str, off: bool) -> dict:
    put = lambda name, x: (d / name).write_text(json.dumps(x, indent=1, ensure_ascii=False, default=lambda t: t.isoformat()), encoding="utf8")
    facts = json.loads((d / "input.json").read_text(encoding="utf8"))
    if facts.pop("day") != day:
        raise ValueError("input.json is for another day")
    contextualize(facts["events"],facts["reconciliation"])
    render(facts["events"],d/f"timeline-{day}.html")
    if facts["unregistered_folders"]:
        raise ValueError(f"add these folders to things and thing_ids first: {facts['unregistered_folders']}")
    t = tree(d)
    for x in facts["told"]:
        x["todoist_id"] = x["todoist_id"] or (t["rest_id"] if x["kind"] == "rest" else None)
    for name, rows in facts.items():
        if name != "events":
            put(f"{name}.json", rows)
    put("tree.json", t)
    cs, f = collect(d)
    put("clues.json", cs)
    if not f.located(day):
        raise ValueError(f"{day}: no position from his phone, so there is no saying where he was. No sheet written")
    cs = load(d / "clues.json")
    sheet = Day(day, cs, off)
    blocks, ends = sheet.sheet()
    full = written(day, blocks, ends, sheet.questions(blocks), cs, f.things)
    reconciliation = facts["reconciliation"]
    full["purposes"] = reconciliation["intervals"]
    full["coverage"] = {k:v for k,v in reconciliation.items() if k not in ("intervals","findings","sessions")}
    print("Reconciliation", day, len(full["purposes"]), full["coverage"])
    full["events"] = facts["events"]
    put(f"sheet-{day}.json", full)
    rows = assign([full], facts["links"], t)
    cursor = datetime.fromisoformat(full["blocks"][0]["start"])
    for row in rows:
        if datetime.fromisoformat(row["start"]) != cursor or row["minutes"] <= 0:
            raise ValueError("Gap, overlap or invalid duration in day allocations")
        cursor += timedelta(minutes=row["minutes"])
    if cursor != datetime.fromisoformat(full["blocks"][-1]["end"]):
        raise ValueError("Allocations do not cover the full day")
    products = reconstruct(facts, rows, full["blocks"])
    render_purposes(day, full["blocks"], full["purposes"], facts["review_topics"], rows, facts["events"],
                    products, d/f"purpose-{day}.html")
    put("reconstruction.json", products)
    put("assigned.json", rows)
    put("balance.json", balance(rows, t))
    # Only what can't be looked up again: names come from the ids, and the evidence from day_input.
    lean = lambda x: {k: v for k, v in x.items() if v not in (None, [])}
    edge = lambda e: {"at": e["at"], "measured": e["measured"]}
    saved = {"day": day, "reconciliation": reconciliation, "sheet": {"coverage": full["coverage"], "up": edge(full["up"]), "bed": edge(full["bed"]), "questions": [lean(q) for q in full["questions"]], "blocks": [
        lean({"start": b["start"], "end": b["end"], "kind": b["kind"], "place_id": b["place"] and b["place"]["thing_id"], "sport": b["sport"]}) for b in full["blocks"]]},
        "time": [lean({k: v for k, v in r.items() if k != "day"}) for r in rows]}
    saved["sheet"]["reconstruction"] = products
    (d / "saved.json").write_text(json.dumps(saved, ensure_ascii=False, separators=(",", ":")), encoding="utf8")
    return saved


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--day", required=True)
    ap.add_argument("--off", action="store_true")
    a = ap.parse_args()
    build(Path(a.dir), a.day, a.off)
    print(Path(a.dir) / "saved.json")


if __name__ == "__main__":
    main()
