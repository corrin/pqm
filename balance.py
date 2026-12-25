#!/usr/bin/env python3
"""Node 4 of the pipeline: how his time compares with his own targets, one layer at a time.

    python3 balance.py --dir RUN_DIR          reads assigned.json and tree.json, writes balance.json

tree.json: {"rest_id": ..., "day_job_id": ..., "nodes": [{id, parent_id, name, target, ongoing}]}, straight from Todoist.
  target is the "Target: N%" in the description, or null. A project has no parent_id. The branch rest_id has a share of all his
  free time; everything else shares what's left. day_job_id is the day job: it isn't free time, so it is left out.
  offline_id is the branch whose time leaves no trace on a computer: only it, and what's under it, can own a blank at home.
  Unexplained computer time is the other way round.

A layer is one node and its children. Children are compared only with each other, on their share of that node's own time, so
too much Home Automation is a problem inside Fun projects and nowhere above it. Each child gets one status:
  under, about right, over   his share against the target, true wherever the unexplained time really went
  not known                  the unexplained time could change the answer
  no target                  nothing to compare with
A layer without targets whose time nearly all went to one child of several gets lopsided: that child's id.
It says how things stand. It never moves a target and never picks what to do about it.
"""
from __future__ import annotations

import argparse
import json
from collections import defaultdict
from pathlib import Path

NEAR = 1.5          # within this factor of the target, either way, is about right
LOPSIDED = 0.75     # one child with this much of its branch, when there are at least three to choose from
ENOUGH = 120        # minutes in a branch before its balance means anything
TOP = "free time"


def status(had, total, mine, theirs, share) -> str:
    """One answer, given only if it holds whether the unknown minutes were this child's (mine) or its siblings' (theirs)."""
    if total + max(mine, theirs) < ENOUGH:
        return "not known"
    word = lambda x: "under" if x * NEAR < share else "over" if x > share * NEAR else "about right"
    low = word(had / (total + theirs)) if total + theirs else None
    high = word((had + mine) / (total + mine)) if total + mine else None
    return low if low == high and low else "not known"


def balance(rows: list[dict], tree: dict) -> dict:
    nodes, kids, own = {n["id"]: n for n in tree["nodes"]}, defaultdict(list), defaultdict(float)
    rest, job = tree["rest_id"], tree["day_job_id"]
    for i, n in nodes.items():
        if i not in (rest, job):
            kids[n["parent_id"]].append(i)
    blank = sum(r["minutes"] for r in rows if r["status"] == "unknown" and not r["by"])
    screen = sum(r["minutes"] for r in rows if r["status"] in ("unknown","classified") and r["by"])

    def offline(i):
        while i:
            if i == tree["offline_id"]:
                return True
            i = nodes[i]["parent_id"]
        return False

    def could_be(ids):
        """Unexplained minutes that could belong to any of these."""
        return blank * any(map(offline, ids)) + screen * (not all(map(offline, ids)))
    for r in rows:
        if r["status"] == "assigned":
            if r["todoist_id"] not in nodes:
                raise ValueError(f"{r['todoist_id']} isn't in the tree")
            own[r["todoist_id"]] += r["minutes"]
    kids[rest] = [i for i, n in nodes.items() if n["parent_id"] == rest]

    def total(i):
        return own[i] + sum(total(k) for k in kids[i])

    def line(i, had, whole, share, siblings):
        return {"id": i, "name": nodes[i]["name"], "minutes": round(had),
                "share": round(had / whole, 3) if whole else None, "target": round(share, 3) if share else None,
                "status": status(had, whole, could_be([i]), could_be(siblings), share) if share else "no target"}

    layers = []

    def layer(i, name, children, whole):
        """Children's targets are shares of each other: they are scaled to add up to one."""
        aimed = sum(nodes[k]["target"] or 0 for k in children)
        inside = sum(total(k) for k in children)
        got = {"id": i, "name": name, "minutes": round(whole), "children": [
            line(k, total(k), inside, (nodes[k]["target"] or 0) / aimed if aimed else 0, [x for x in children if x != k]) for k in children]}
        top = max(children, key=total)
        plain = [k for k in children if not nodes[k]["target"]]
        got["lopsided"] = top if len(plain) == len(children) >= 3 and inside >= ENOUGH and total(top) >= LOPSIDED * (inside + could_be([k for k in children if k != top])) else None
        layers.append(got)
        for k in children:
            if kids[k]:
                layer(k, nodes[k]["name"], kids[k], total(k))

    projects = [k for k in kids[None] if nodes[k]["target"]]
    r, others = total(rest), sum(total(p) for p in projects)
    share = nodes[rest]["target"] / 100
    layers.append({"id": TOP, "name": TOP, "minutes": round(r + others), "lopsided": None, "children": [line(rest, r, r + others, share, projects)]})
    layer("projects", "everything else", projects, others)
    if kids[rest]:
        layer(rest, nodes[rest]["name"], kids[rest], r)
    needs = defaultdict(float)
    for x in rows:
        if x["status"] in ("unknown","classified"):
            needs[json.dumps(x["by"])] += x["minutes"]
    return {"days": sorted({x["day"] for x in rows}), "day_job_minutes": round(own[job]), "blank_minutes": round(blank), "unlinked_minutes": round(screen),
            "needs_a_link": [{"by": json.loads(k), "minutes": round(m)} for k, m in sorted(needs.items(), key=lambda x: -x[1])], "layers": layers}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    d = Path(ap.parse_args().dir)
    got = balance(json.loads((d / "assigned.json").read_text()), json.loads((d / "tree.json").read_text()))
    (d / "balance.json").write_text(json.dumps(got, indent=1, ensure_ascii=False))
    print(d / "balance.json")


if __name__ == "__main__":
    main()
