#!/usr/bin/env python3
"""Corrin's priority-queue planner: top-down budgets first, then slots.

Stdlib only. Run:
    python3 pqm_planner.py --dir RUN_DIR --now 2026-11-28T16:25 [--days 7]

RUN_DIR holds the day's inputs:
    tasks.tsv        open Todoist tasks and area headers (format below)
    events.json      {"events": [...]} primary calendar, as the Calendar connector returns them
    family.json      {"events": [...]} Family calendar
    timelog.csv      the view time_counted from Neon, header day,minutes,project_id,kind,node_id
                     (project_id = top-level Todoist project; kind work|rest. Both kinds count toward
                     targets; rest = time spent with people, which also builds an ongoing task's strength)
    config.json      optional overrides of DEFAULT_CONFIG
    review.tsv       this morning's check of each task, header id<TAB>verdict<TAB>evidence.
                     verdict "book" = checked today, still open and his; anything else
                     (done, not-mine, stale, question, not-now) keeps the task off the calendar.
and receives plan.json (desired blocks, calendar diff, budget report).

tasks.tsv columns (tab separated, header row):
    id  parent  proj  title  labels  due  recurring  est  phone  target
  proj    a Todoist project id
  labels  comma separated
  due     YYYY-MM-DD, or YYYY-MM-DDTHH:MM for a task fixed to a time (a collection slot,
          an appointment): it is booked at exactly that time, and meals it overlaps are dropped
  est     estimate_minutes from the task's JSON block (blank for headers and waiting items)
  phone   1 if the description says phone is fine
  target  the "Target: N%" number from the description, if any
  rebound the "Rebound: N days" number from the description, if any (applies to the whole branch)
A second file projects.tsv lists: id  name  target  (target from the project description).

Scores only ever sort. No score keeps a task or a person out; budgets decide how much, scores
decide what order. A job's score is its title score. A task labelled "ongoing" is never finished
(a friend to keep in touch with, a kind of exercise): its title score is its strength,
and having done it recently takes most of that off for a while. The penalty wears off,
faster for a stronger one. Time spent together (rest rows) also builds the strength: seeing
someone lowers them for now and raises them for later. Nothing is ruled out and nothing falls due; who or what comes
up next is just whichever scores highest. See current_score(). The order is only rough, so
when a branch has several, the block is "<branch>: pick one" and offers the top few (top_n): sort, then take n, so there's a choice without a long list.

Review gate: no task is booked on trust. If a block in the plan is for a task with
no "book" row in review.tsv, plan.json has status "needs_review", lists those
tasks under "unreviewed", and has empty keep/update/create/delete so nothing can
be applied. Check each listed task, add its row, run again, until status is "ok".

Order of decisions (the whole point):
  1. Capacity. For each day: home time minus fixed events and meals = free minutes.
  2. Top split. Free minutes -> rest and family (rest_branch: its Target is a share of all
     free time) and sessions (everything else). It is tracked like any other target: over it
     in the 4-week log means less this week, under it means more.
     Rest minutes are fixed per day before anything is placed.
  3. Session split. Sessions -> projects by their Targets, nudged toward the
     4-week log, then down each project's tree by child Targets, nudged the same way.
     Routines (recurring chores, exercise) are charged to their own branch first.
  4. Selection. Each budget is filled with that branch's best tasks by current score,
     less what that branch has already had this week.
     Due and overdue tasks are always selected. Unspent budget moves to siblings,
     then other projects, then rest and family.
  5. Placement. Selected tasks go into slots, deadlines first, never exceeding
     a day's session minutes.
  6. No slot is empty and none just says "rest". Rest time, and anything left over, is filled
     with named things to do from the rest branch (a film, a game of Go), best score first,
     whatever has had least time this week first. The runners-up go in the block's description.
     A task labelled `setup` only happens if someone is asked first (see a friend). It gets a slot
     on a day off at least setup_days ahead, and a 15-minute "Arrange for Sat" block now. Once
     arranged it is a real calendar event; if nobody can, the next run gives the slot away.
     A target with nothing to suggest is listed in report.no_suggestions.
"""
from __future__ import annotations

import argparse
import csv
import io
import json
import math
import re
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

TZ = "Pacific/Auckland"
DEFAULT_CONFIG = {
    # The Todoist branch "* Rest & family": it sits under Personal but counts as a project of its own, and
    # its Target is a share of ALL free time; the projects share what's left.
    "rest_branch": "6hp9pCp9P3JCQXGh",
    "rest_share": 0.30,          # used only if that branch has no Target
    "log_nudge": 0.5,            # how far to move toward last 4 weeks' shortfall (0 = targets only)
    "coverage": 1.0,             # share of the last 4 weeks' waking time that is accounted for (view `coverage`):
                                 # the less is known, the less the log may move anything away from its target
    "admin_branches": ["6hp9cpG8r9xfP6Gh", "6hgGRXcwX25M3xh7"],  # Life admin, MSM admin: evenings, never mornings
    "admin_from": "19:00",
    "admin_minutes": 30,         # kept free for admin at the start of each evening while there is any
    "nudge_clip": [0.5, 1.5],    # a project's weekly share stays within these multiples of its target
    "home_weekday": ["17:00", "21:30"],   # he gets home ~5pm; devices off at 21:30
    "home_weekend": ["08:30", "22:00"],   # bed at 22:00
    "home_leave": ["07:00", "22:00"],
    "days_off": [],              # leave, as [first, last] dates; from the `constraint` facts
    "setup_days": 2,             # tasks labelled `setup` need this much notice
    "setup_start": "14:00",
    "setup_skip": ["2026-12-24"],  # days off when asking someone over would be odd
    "special_days": {"2026-12-25": "Christmas Day with the family"},  # nothing else is planned
    "lunch_phone": ["12:30", "13:00"],    # weekday lunch at work: phone-only tasks, outside home time
    "same_day_score": 75,
    "min_block": 15,
    "cooking_weekdays": [3, 4],  # Thu, Fri: Corrin cooks
    "esme_cooks_weekdays": [2],  # Wed
    "bike_home_weekdays": [],    # none now he drives Nathan to and from work
    "home_first": ["Walk the dogs, or work admin", 45],  # 17:00 on a work day he isn't cooking
    "away_dates": [],            # days an all-day event really does take him out from 08:30 to 17:00
    "weekend_push": ["6hgGRXhvm5Hc4XJ9"],  # Exercise: what the week missed goes on Saturday and Sunday first
    "min_part": 45,
    "recency_penalty": 0.9,      # share of an ongoing task's strength taken off on the day it was done
    "strength_per_doubling": 5,  # strength gained by 1 hour together in the last year, again by 3, by 7, by 15...
    "strength_max": 90,
    "top_n": 5,                  # how many options a "pick one" block offers
    # 90 suits about one contact a week among a dozen friends: strength 80 comes up every 3-4 weeks,
    # 50 every couple of months, 25 about once a year. Much shorter and the weaker ones never surface.
    "recency_half_life": 90,     # days for half that penalty to wear off at strength 50; a branch's "Rebound: N days" overrides
    "rest_floor_weekday": 45,    # every weekday evening ends with at least this much rest              # a long task may be split into parts of at least this many minutes
    # Until `until` (inclusive), a task labelled "computer" gets no block longer than
    # max_minutes unless its score is at least min_score: no home office, only a
    # short stretch at the kitchen table.
    "computer_limit": {"until": "2026-12-05", "max_minutes": 15, "min_score": 80},
    # Until `until` (inclusive), tasks in these top-level projects are only small jobs fitted in
    # around leave: no block longer than max_minutes, and at most per_day minutes of them a day.
    "light_work": {"until": "2000-01-01", "projects": [], "max_minutes": 60, "per_day": 60},
    "keep_andrea": ["6hp8v9vMwwcV6jjh", "6hp8v9vXp7q4g7P9"],  # washing, groceries are his weekend jobs
    "routine_days": {            # recurring tasks that belong on particular weekdays (0 = Mon)
        "6hp8v9xR9wQPqGmh": [5, 6],  # plan meals
        "6hp8v9vXp7q4g7P9": [5, 6],  # groceries
        "6hp8v9vMwwcV6jjh": [5, 6],  # washing
        "6hp8vC464jxGM4hh": [5, 6],  # lawns
        "6hp8v9r3V2mjfHQh": [5, 6],  # walk dogs (every Sat and Sun)
        "6hp8v9r483cHm8c9": [0, 1, 2, 3, 4, 5, 6],  # weights, spaced by its interval
    },
    "routine_order": ["6hp8v9xR9wQPqGmh", "6hp8v9vXp7q4g7P9"],  # plan meals before groceries
    # NZ public holidays (observed dates): a day off, planned like a weekend.
    "holidays": ["2026-12-25", "2026-12-28", "2027-01-01", "2027-01-04", "2027-02-08",
                 "2027-03-26", "2027-03-29", "2027-04-26"],
}

SCORE_RE = re.compile(r"^\[(\d{1,3})\]\s*")
TASK_LINK_RE = re.compile(r"/task/(\w+)")


def hm(s: str) -> time:
    h, m = s.split(":")
    return time(int(h), int(m))


def mins(a: datetime, b: datetime) -> int:
    return int((b - a).total_seconds() // 60)


# ---------------------------------------------------------------- inputs

@dataclass
class Node:
    id: str
    parent: str | None          # parent node id ("p:<proj>" for top level)
    title: str
    score: int | None
    labels: set[str]
    due: date | None
    recurring: str | None
    est: int
    phone: bool
    target: float | None
    children: list[str] = field(default_factory=list)
    at: datetime | None = None  # set time, when the due has one
    rebound: float | None = None  # days for half the recency penalty to wear off, for this branch


def load_tree(run: Path):
    nodes: dict[str, Node] = {}
    for r in csv.DictReader(open(run / "projects.tsv"), delimiter="\t"):
        nodes["p:" + r["id"]] = Node("p:" + r["id"], "root", r["name"], None, set(), None, None, 0, False,
                                     float(r["target"]) if r.get("target") else None)
    for r in csv.DictReader(open(run / "tasks.tsv"), delimiter="\t"):
        m = SCORE_RE.match(r["title"])
        parent = r["parent"] or ("p:" + r["proj"])
        nodes[r["id"]] = Node(r["id"], parent, r["title"], int(m.group(1)) if m else None,
                              set(filter(None, (r.get("labels") or "").split(","))),
                              date.fromisoformat(r["due"][:10]) if r.get("due") else None,
                              r.get("recurring") or None, int(r["est"]) if r.get("est") else 15 if m else 0,
                              r.get("phone") == "1", float(r["target"]) if r.get("target") else None,
                              at=datetime.fromisoformat(r["due"]) if len(r.get("due") or "") > 10 else None,
                              rebound=float(r["rebound"]) if r.get("rebound") else None)
    for n in nodes.values():
        if n.parent in nodes:
            nodes[n.parent].children.append(n.id)
    return nodes


REVIEW_VERDICTS = {"book", "done", "not-mine", "stale", "question", "not-now"}


def load_review(run: Path) -> dict[str, tuple[str, str]]:
    """review.tsv -> {task id: (verdict, evidence)}. Missing file: nothing reviewed."""
    p = run / "review.tsv"
    if not p.exists():
        return {}
    out = {}
    for r in csv.DictReader(open(p), delimiter="\t"):
        v = (r.get("verdict") or "").strip()
        if v not in REVIEW_VERDICTS:
            raise ValueError(f"review.tsv: task {r.get('id')}: verdict {v!r} is not one of {sorted(REVIEW_VERDICTS)}")
        if not (r.get("evidence") or "").strip():
            raise ValueError(f"review.tsv: task {r.get('id')}: evidence is empty")
        out[r["id"].strip()] = (v, r["evidence"].strip())
    return out


def is_pqm(e) -> bool:
    return "pqm" in [l.strip() for l in (e.get("description") or "").splitlines()]


def local_dt(v) -> datetime:
    return datetime.fromisoformat(v["dateTime"]).astimezone(ZoneInfo(TZ)).replace(tzinfo=None)


def load_busy(run: Path, now: datetime, away=()):
    """Busy spans from both calendars, and tasks he has already planned himself.

    Only an event that hasn't ended counts as planning its task: a past event linked
    to a recurring task (last week's groceries) must not suppress this week's block."""
    busy, linked, pqm_existing = [], set(), []
    for fname in ("events.json", "family.json"):
        p = run / fname
        if not p.exists():
            continue
        for e in json.loads(p.read_text())["events"]:
            if e.get("status") == "cancelled":
                continue
            if is_pqm(e):
                if fname == "events.json" and "dateTime" in e["start"]:
                    pqm_existing.append(e)
                continue
            m = TASK_LINK_RE.search(e.get("description") or "")
            ended = (date.fromisoformat(e["end"]["date"]) <= now.date() if "date" in e["end"]
                     else local_dt(e["end"]) <= now)
            if m and not ended:
                linked.add(m.group(1))
            if "date" in e["start"]:
                d0, d1 = date.fromisoformat(e["start"]["date"]), date.fromisoformat(e["end"]["date"])
                while d0 < d1:  # an all-day event is a reminder unless the run says he's out that day
                    if d0.isoformat() not in away:
                        d0 += timedelta(days=1)
                        continue
                    busy.append((datetime.combine(d0, time(8, 30)), datetime.combine(d0, time(17, 0)), e["summary"]))
                    d0 += timedelta(days=1)
            else:
                busy.append((local_dt(e["start"]), local_dt(e["end"]), e.get("summary", "")))
    return busy, linked, pqm_existing


def logged_minutes(run: Path, start: date, nodes, rest_node: str) -> dict[str, float]:
    """Last 4 weeks of logged time by project node ("p:<id>"), work and rest alike:
    an afternoon with a friend is time spent on friendships."""
    out: dict[str, float] = {}
    p = run / "timelog.csv"
    if not p.exists():
        return out
    for row in csv.DictReader(io.StringIO(p.read_text())):
        d = date.fromisoformat(row["day"][:10])
        if start - timedelta(days=28) <= d < start:
            nid = (row.get("node_id") or "").removeprefix("task:")
            in_rest = nid in nodes and top_project(nodes, nid) == rest_node
            key = rest_node if in_rest else "p:" + row["project_id"]
            out[key] = out.get(key, 0.0) + float(row["minutes"])
    return out


def logged_by_node(run: Path, start: date, skip) -> dict[str, float]:
    """Last 4 weeks of logged time by task id. Used to nudge the split between branches.
    `skip` holds routines: they come off the session time before the split."""
    out: dict[str, float] = {}
    for d, minutes, kind, nid in node_rows(run):
        if nid not in skip and start - timedelta(days=28) <= d < start:
            out[nid] = out.get(nid, 0.0) + minutes
    return out


def last_done_days(run: Path, today: date) -> dict[str, date]:
    """Latest logged day per task id, work or rest."""
    out: dict[str, date] = {}
    for d, _, _, nid in node_rows(run):
        if d <= today:
            out[nid] = max(d, out.get(nid, d))
    return out


def node_rows(run: Path):
    p = run / "timelog.csv"
    if not p.exists():
        return
    for row in csv.DictReader(io.StringIO(p.read_text())):
        node = row.get("node_id") or ""
        if node.startswith("task:"):
            yield date.fromisoformat(row["day"][:10]), float(row["minutes"]), row.get("kind", "work"), node[5:]


def hours_together(run: Path, today: date) -> dict[str, float]:
    """Hours of `rest` logged per task id over the last year."""
    out: dict[str, float] = {}
    for d, minutes, kind, nid in node_rows(run):
        if kind == "rest" and today - timedelta(days=365) <= d <= today:
            out[nid] = out.get(nid, 0.0) + minutes / 60
    return out


def current_score(nodes, nid, last: date | None, today: date, cfg, hours: float = 0) -> float:
    """What a task scores today. Jobs: the title score. Ongoing tasks: strength less a recency penalty.

    score = strength * (1 - penalty * 0.5 ** (days since / half-life)), and the half-life shrinks as
    strength grows, so a strong one rebounds quickly and a weak one stays low for longer."""
    n = nodes[nid]
    if "ongoing" not in n.labels or not n.score:
        return n.score
    strength = max(n.score, min(n.score + cfg["strength_per_doubling"] * math.log2(1 + hours), cfg["strength_max"]))
    if last is None:
        return strength
    x, half = nid, None
    while half is None and x in nodes:
        half, x = nodes[x].rebound, nodes[x].parent
    half = (half or cfg["recency_half_life"]) * 50 / strength
    return strength * (1 - cfg["recency_penalty"] * 0.5 ** ((today - last).days / half))


# ---------------------------------------------------------------- 1. capacity

@dataclass
class Fixed:
    start: datetime
    end: datetime
    title: str
    why: str


def is_holiday(d: date, cfg) -> bool:
    return d.isoformat() in cfg.get("holidays", [])


def on_leave(d: date, cfg) -> bool:
    return any(a <= d.isoformat() <= b for a, b in cfg["days_off"])


def day_off(d: date, cfg) -> bool:
    return d.weekday() >= 5 or is_holiday(d, cfg) or on_leave(d, cfg)


def home_hours(d: date, cfg):
    return cfg["home_leave" if on_leave(d, cfg) else "home_weekend" if day_off(d, cfg) else "home_weekday"]


def meals_and_commute(d: date, cfg) -> list[Fixed]:
    a, b = home_hours(d, cfg)
    if d.isoformat() in cfg["special_days"]:
        return [Fixed(datetime.combine(d, hm(a)), datetime.combine(d, hm(b)), cfg["special_days"][d.isoformat()], "A day of its own")]
    wd = d.weekday()
    f = lambda a, b, t, w: Fixed(datetime.combine(d, hm(a)), datetime.combine(d, hm(b)), t, w)
    if day_off(d, cfg):
        return [f("08:30", "09:00", "Breakfast", "Breakfast on a day off"),
                f("12:00", "13:00", "Lunch", "Lunch on a day off"),
                f("17:30", "18:30", "Prepare dinner", "Dinner prep on a day off"),
                f("18:30", "19:30", "Dinner and cleanup", "Dinner on a day off")]
    out = []
    if wd in cfg["bike_home_weekdays"]:
        out.append(f("17:00", "18:30", "Bike home from work", "Tuesday at the MSM office; bike commute"))
    if wd in cfg["cooking_weekdays"]:
        name = ["Mon", "Tue", "Wed", "Thursday", "Friday"][wd]
        return [f("17:00", "18:15", f"Cook dinner ({name} cooking night)", f"{name} cooking night: dinner done by 19:00"),
                f("18:15", "19:00", "Dinner and cleanup", "Dinner after cooking")]
    title, length = cfg["home_first"]
    if wd not in cfg["bike_home_weekdays"]:
        first = datetime.combine(d, hm(a))
        out.append(Fixed(first, first + timedelta(minutes=length), title, "What he usually does when he gets in"))
    if wd in cfg["esme_cooks_weekdays"]:
        out.append(f("18:30", "19:30", "Dinner (Esme cooks) and cleanup", "Esme cooks on Wednesdays"))
    else:
        out.append(f("18:30", "19:30", "Dinner and cleanup", "Weekday dinner"))
    return out


def free_spans(d: date, now: datetime, busy, fixed: list[Fixed], cfg):
    a, b = home_hours(d, cfg)
    spans = [(max(datetime.combine(d, hm(a)), now), datetime.combine(d, hm(b)))]
    for s, e in sorted([(x[0], x[1]) for x in busy] + [(x.start, x.end) for x in fixed]):
        nxt = []
        for p, q in spans:
            if e <= p or s >= q:
                nxt.append((p, q))
            else:
                if s > p:
                    nxt.append((p, s))
                if e < q:
                    nxt.append((e, q))
        spans = nxt
    return [(p, q) for p, q in spans if mins(p, q) >= cfg["min_block"]]


# ---------------------------------------------------------------- 3. budgets

def leaves(nodes, nid):
    n = nodes[nid]
    kids = [c for c in n.children if schedulable_or_header(nodes, c)]
    if not kids:
        return [nid] if n.score is not None else []
    return [l for c in kids for l in leaves(nodes, c)]


def schedulable_or_header(nodes, nid):
    n = nodes[nid]
    return "waiting" not in n.labels


def nudge(shares: dict[str, float], log: dict[str, float], cfg) -> dict[str, float]:
    """Move target shares (summing to 1) toward what the log is short of; returns shares summing to 1."""
    log_total = sum(log.get(k, 0) for k in shares)
    if not log_total:
        return shares
    lo, hi = cfg["nudge_clip"]
    out = {k: min(max(t + cfg["log_nudge"] * cfg["coverage"] * (t - log.get(k, 0) / log_total), lo * t), hi * t)
           for k, t in shares.items()}
    total = sum(out.values())
    return {k: v / total for k, v in out.items()}


def subtree_minutes(nodes, nid, node_log) -> float:
    return node_log.get(nid, 0) + sum(subtree_minutes(nodes, c, node_log) for c in nodes[nid].children)


def split(nodes, nid, minutes: float, budgets: dict[str, float], node_log, cfg):
    """Push a node's minutes down its tree by child Targets, nudged toward the 4-week log;
    untargeted children share the remainder."""
    budgets[nid] = budgets.get(nid, 0) + minutes
    kids = [c for c in nodes[nid].children if leaves(nodes, c)]
    if not kids:
        return
    targeted = [c for c in kids if nodes[c].target is not None]
    untargeted = [c for c in kids if nodes[c].target is None]
    tsum = sum(nodes[c].target for c in targeted)
    if untargeted and tsum < 100:
        pool_share = (100 - tsum) / 100
        scale = 1 / 100
    else:
        pool_share = 0.0
        scale = 1 / tsum if tsum else 0
    shares = nudge({c: nodes[c].target / tsum for c in targeted if nodes[c].target},
                   {c: subtree_minutes(nodes, c, node_log) for c in targeted}, cfg)
    for c in targeted:
        split(nodes, c, minutes * tsum * scale * shares.get(c, 0), budgets, node_log, cfg)
    if untargeted:
        share = minutes * (pool_share if targeted else 1.0)
        budgets["pool:" + nid] = budgets.get("pool:" + nid, 0) + share


def day_targets(nodes, rest_node, rest_share, free: dict, blocks) -> list[dict]:
    """Each day, for every branch with a target: the minutes its target comes to and the minutes booked for it.
    Straight from his targets, with no nudging: this is what the day is measured against."""
    share = {rest_node: rest_share} if rest_node in nodes else {}

    def down(kids, part):
        aimed = sum(nodes[k].target or 0 for k in kids)
        for k in kids:
            if nodes[k].target:
                share[k] = part * nodes[k].target / aimed
                down([c for c in nodes[k].children if c != rest_node], share[k])

    down([p for p in nodes if p.startswith("p:") and p != rest_node], 1 - share.get(rest_node, 0))
    booked = {}
    for b in blocks:
        x = b["task_id"]
        while x in nodes:
            key = (b["start"].date(), x)
            booked[key] = booked.get(key, 0) + mins(b["start"], b["end"])
            x = nodes[x].parent
    return [{"day": d.isoformat(), "todoist_id": i.removeprefix("p:"), "name": SCORE_RE.sub("", nodes[i].title).lstrip("* "),
             "target_min": round(free[d] * s), "booked_min": round(booked.get((d, i), 0))} for d in free for i, s in share.items()]


def owner(nodes, budgets, leaf):
    """The budget a leaf draws from: nearest ancestor with its own budget line, or that ancestor's pool."""
    x = leaf
    while True:
        p = nodes[x].parent
        if p == "root":
            return x
        if x in budgets and nodes[x].target is not None:
            return x
        if "pool:" + p in budgets:
            return "pool:" + p
        x = p


def ancestors(nodes, nid) -> set[str]:
    out = set()
    while nid in nodes:
        out.add(nid)
        nid = nodes[nid].parent
    return out


def top_project(nodes, nid):
    while nodes[nid].parent != "root":
        nid = nodes[nid].parent
    return nid


# ---------------------------------------------------------------- planner

def occurrences(n: Node, start: date, end: date, routine_days):
    """Dates a task needs a block on within [start, end]. Non-recurring: one (or none)."""
    if not n.recurring:
        return [n.due] if (n.due is None or n.due <= end) else []
    if n.due is None or n.due > end:
        return []
    rec = n.recurring.lower()
    days = [start + timedelta(days=i) for i in range((end - start).days + 1)]
    if "sat" in rec or "sun" in rec:
        want = {5} if "sat" in rec else set()
        if "sun" in rec:
            want.add(6)
        return [d for d in days if d.weekday() in want]
    m = re.search(r"every!?\s+(\d+)?\s*day", rec)
    if m:
        step = int(m.group(1) or 1)
        first = max(n.due, start)  # done recently: the next one is due later, not today
        return [first + timedelta(days=i) for i in range(0, (end - first).days + 1, step)]
    return [max(n.due, start)]


def plan(run: Path, now: datetime, days: int):
    cfg = dict(DEFAULT_CONFIG)
    if (run / "config.json").exists():
        cfg.update(json.loads((run / "config.json").read_text()))
    nodes = load_tree(run)
    rest_node = cfg["rest_branch"]
    if rest_node in nodes:  # lift it out of its project: it has its own share
        kids = nodes[nodes[rest_node].parent].children if nodes[rest_node].parent in nodes else []
        if rest_node in kids:
            kids.remove(rest_node)
        nodes[rest_node].parent = "root"
    busy, linked, existing = load_busy(run, now, cfg["away_dates"])
    review = load_review(run)
    rejected = {nid for nid, (v, _) in review.items() if v != "book"}
    start = now.date()
    end = start + timedelta(days=days - 1)
    # tasks fixed to a set time: booked exactly then; they take the time like any other event
    timed = [nid for nid, n in nodes.items() if n.at and not n.recurring and n.score is not None
             and n.est and "waiting" not in n.labels and "parked" not in n.labels and nid not in linked
             and nid not in rejected and n.at >= now and n.at.date() <= start + timedelta(days=days - 1)]
    for nid in timed:
        busy.append((nodes[nid].at, nodes[nid].at + timedelta(minutes=nodes[nid].est), nodes[nid].title))
        linked.add(nid)
    climit = cfg["computer_limit"]
    climit_until = date.fromisoformat(climit["until"])

    lwork = cfg["light_work"]
    lwork_until = date.fromisoformat(lwork["until"])
    lwork_projects = {"p:" + p for p in lwork["projects"]}

    def light(nid, d: date) -> bool:
        return d <= lwork_until and top_project(nodes, nid) in lwork_projects

    def computer_blocked(n: Node, d: date, length: int) -> bool:
        return ("computer" in n.labels and d <= climit_until and length > climit["max_minutes"]
                and n.score < climit["min_score"])

    # ---- 1. capacity
    day_list = [start + timedelta(days=i) for i in range(days)]
    fixed = {d: [f for f in meals_and_commute(d, cfg)
                 if f.end > now and not any(s < f.end and e > f.start for s, e, _ in busy)] for d in day_list}
    spans = {d: free_spans(d, now, busy, fixed[d], cfg) for d in day_list}
    free = {d: sum(mins(p, q) for p, q in spans[d]) for d in day_list}
    total_free = sum(free.values())

    # ---- which tasks are candidates
    def usable(nid):
        n = nodes[nid]
        if n.score is None or "waiting" in n.labels or "parked" in n.labels or nid in linked:
            return False
        if nid in rejected:
            return False
        if "mostly-andrea" in n.labels and nid not in cfg["keep_andrea"]:
            return False
        if "someone-else" in n.labels:
            return False
        return not [c for c in n.children if nodes[c].score is not None and "waiting" not in nodes[c].labels]

    cands = [nid for nid in nodes if not nid.startswith("p:") and usable(nid)]
    done_on = last_done_days(run, start)
    hours = hours_together(run, start)
    score = {nid: current_score(nodes, nid, done_on.get(nid), start, cfg, hours.get(nid, 0)) for nid in cands}
    # best first; between equals, the one longest undone
    rank = lambda nid: (-score[nid], done_on.get(nid, date.min) if "ongoing" in nodes[nid].labels else date.min)
    fun = [nid for nid in cands if top_project(nodes, nid) == rest_node]  # things to do in rest time
    jobs_in_rest = [nid for nid in fun if "ongoing" not in nodes[nid].labels]
    fun = [nid for nid in fun if nid not in jobs_in_rest]
    cands = [nid for nid in cands if nid not in fun and nid not in jobs_in_rest]
    # things that only happen if someone is asked first (see a friend, a family outing)
    setups = [nid for nid in sorted(cands + fun, key=rank) if "setup" in nodes[nid].labels]
    cands, fun = [x for x in cands if x not in setups], [x for x in fun if x not in setups]
    routines = [nid for nid in cands if nodes[nid].recurring and nid in cfg["routine_days"]]

    # ---- 2. top split: rest is decided now, per day, before any task is placed
    target = nodes[rest_node].target if rest_node in nodes else None
    rest_target = target / 100 if target else cfg["rest_share"]
    log = logged_minutes(run, start, nodes, rest_node)
    rest_share = rest_target
    if log.get(rest_node):  # none logged at all means unknown, not zero
        others_logged = sum(v for k, v in log.items() if k != rest_node)
        rest_share = nudge({"rest": rest_target, "other": 1 - rest_target},
                           {"rest": log[rest_node], "other": others_logged}, cfg)["rest"]
    total_rest = round(total_free * rest_share)
    rest_q = {}
    for d in day_list:
        owed = round(total_rest * free[d] / (total_free or 1) / 5) * 5
        if not day_off(d, cfg):
            owed = max(owed, cfg["rest_floor_weekday"])
        rest_q[d] = min(owed, free[d])

    # ---- 2a. days off that need arranging: the slot itself, and a job now to ask someone
    node_all = logged_by_node(run, start, set())
    logged_total = sum(log.values())

    def over_target(nid):
        """Has this task's branch had more than its share of the last 4 weeks?"""
        if not logged_total:
            return False
        if top_project(nodes, nid) == rest_node:
            return log.get(rest_node, 0) / logged_total > rest_target
        x, want_share = nodes[nid].parent, 1 - rest_target
        had = subtree_minutes(nodes, x, node_all) / logged_total
        while x != "root":
            want_share *= (nodes[x].target or 100) / 100
            x = nodes[x].parent
        return had > want_share

    arranged, asks, taken = [], [], set()
    for nid in setups:
        n = nodes[nid]
        if over_target(nid):
            continue
        for d in day_list:
            if d in taken or d.isoformat() in cfg["setup_skip"] or not day_off(d, cfg) or (d - start).days < cfg["setup_days"]:
                continue
            s_ = datetime.combine(d, hm(cfg["setup_start"]))
            e_ = s_ + timedelta(minutes=n.est)
            hit = next((sp for sp in spans[d] if sp[0] <= s_ and e_ <= sp[1]), None)
            if not hit:
                continue
            spans[d].remove(hit)
            spans[d] = sorted(spans[d] + [x for x in ((hit[0], s_), (e_, hit[1])) if mins(*x) >= cfg["min_block"]])
            taken.add(d)
            if top_project(nodes, nid) == rest_node:
                rest_q[d] = max(0, rest_q[d] - n.est)
            else:  # the visit takes that day's room, so its rest moves to the other days
                moved = min(rest_q[d], n.est)
                rest_q[d] -= moved
                others_ = [x for x in day_list if x != d and x not in taken and spans[x]]
                for x in others_:
                    rest_q[x] = min(rest_q[x] + round(moved / len(others_) / 5) * 5, sum(mins(*y) for y in spans[x]))
            options = [x for x in sorted(cands, key=rank) if "ongoing" in nodes[x].labels and nodes[x].parent == n.parent]
            name = SCORE_RE.sub("", n.title)
            arranged.append({"task_id": nid, "summary": f"{name} (if arranged)", "start": s_, "end": e_, "est": n.est,
                             "why": f"score {score[nid]:.0f}; needs arranging first", "options": options[:cfg["top_n"]]})
            asks.append({"task_id": nid, "summary": f"Arrange for {d:%a} {d.day} {d:%b}: {name}", "est": 15, "options": options[:cfg["top_n"]],
                         "why": f"so that {d:%A} happens"})
            break
    # Reserve each day's rest now, as one block at the end of the day's working time,
    # so the number and length of rest blocks are set before any task is placed.
    reserved = {}
    admin = {nid for nid in cands if "admin" in nodes[nid].labels or any(b in ancestors(nodes, nid) for b in cfg["admin_branches"])}
    admin_from = hm(cfg["admin_from"])
    for d in day_list:
        need = rest_q[d]
        new, res = [], []
        for p_, q_ in reversed(spans[d]):
            if need > 0:
                keep = cfg["admin_minutes"] if admin and p_.time() >= admin_from else 0
                take = max(0, min(need, mins(p_, q_) - keep))
                cut = q_ - timedelta(minutes=take)
                res.insert(0, (cut, q_))
                need -= take
                if mins(p_, cut) >= cfg["min_block"]:
                    new.insert(0, (p_, cut))
                elif cut > p_:
                    res.insert(0, (p_, cut))  # sliver too short to use: rest too
            else:
                new.insert(0, (p_, q_))
        spans[d] = new
        reserved[d] = res
    session_cap = {d: sum(mins(p_, q_) for p_, q_ in spans[d]) for d in day_list}
    session_total = sum(session_cap.values())

    # ---- placement machinery (used by every stage below)
    cursor = {d: [list(s) for s in spans[d]] for d in day_list}
    used = {d: 0 for d in day_list}
    lunch_used = {d: 0 for d in day_list}
    blocks, unplaced = [], []
    for nid in timed:
        n = nodes[nid]
        blocks.append({"task_id": nid, "summary": n.title, "start": n.at, "end": n.at + timedelta(minutes=n.est),
                       "why": f"score {n.score}; set time {n.at:%H:%M}", "est": n.est})
    last_done: dict[str, date] = {}
    arranged_min = 0
    pushed: set[str] = set()
    booked_by: dict[str, float] = {}  # budget line -> minutes placed

    def period(nid):
        m = re.search(r"every!?\s+(\d+)?\s*day", (nodes[nid].recurring or "").lower())
        return int(m.group(1) or 1) if m else 7

    light_used = {d: 0 for d in day_list}

    def light_room(nid, d):
        if not light(nid, d):
            return 10 ** 6
        return max(0, min(lwork["max_minutes"], lwork["per_day"] - light_used[d]))

    def try_place(nid, d, allow_lunch, length, evening=False):
        spot = _try_place(nid, d, allow_lunch, length, evening)
        if spot and light(nid, d):
            light_used[d] += length
        return spot

    def _try_place(nid, d, allow_lunch, length, evening=False):
        n = nodes[nid]
        if computer_blocked(n, d, length) or length > light_room(nid, d):
            return None
        if allow_lunch and n.phone and not day_off(d, cfg) and n.score < cfg["same_day_score"]:
            a, b = (datetime.combine(d, hm(x)) for x in cfg["lunch_phone"])
            s = max(a + timedelta(minutes=lunch_used[d]), now)
            if s + timedelta(minutes=length) <= b and not any(x < s + timedelta(minutes=length) and y > s for x, y, _ in busy):
                lunch_used[d] = mins(a, s) + length
                return (s, s + timedelta(minutes=length), "phone is fine")
        if used[d] + length > session_cap[d]:
            return None
        for sp in cursor[d]:
            if mins(sp[0], sp[1]) >= length and not ("daytime" in n.labels and sp[0].hour >= 17) \
                    and (nid not in admin or sp[0].hour >= 12) and (not evening or sp[0].time() >= admin_from):
                s = sp[0]
                sp[0] = s + timedelta(minutes=length)
                used[d] += length
                return (s, s + timedelta(minutes=length), "")
        return None

    def unplace(spots, nid=None):
        for s_, e_, note in spots:
            if nid is not None and light(nid, s_.date()):
                light_used[s_.date()] -= mins(s_, e_)
            if note:
                continue
            d = s_.date()
            used[d] -= mins(s_, e_)
            for c in cursor[d]:
                if c[0] == e_:
                    c[0] = s_
                    break
            else:
                cursor[d].append([s_, e_])
                cursor[d].sort()

    def room(d):
        return min(max([mins(a_, b_) for a_, b_ in cursor[d]] + [0]), session_cap[d] - used[d])

    def place(nid, occ, cand_days, why_extra=""):
        """Put a task in the first day that fits; split long tasks into parts if no single gap is long enough."""
        n = nodes[nid]

        def attempt(days):
            for d in days:
                sp_ = try_place(nid, d, nid not in routines, n.est)
                if sp_:
                    return [sp_]
            spots = []
            # small jobs on light-work days may come in shorter parts, so a 75-minute job still fits
            mp = 30 if any(light(nid, d) for d in days) else cfg["min_part"]
            if nid not in routines and n.est >= 2 * mp:
                left = n.est
                for d in days:
                    while left > 0:
                        take = min(left, room(d), light_room(nid, d))
                        if left - take and left - take < mp:
                            take = left - mp
                        if take < mp:
                            break
                        sp_ = try_place(nid, d, False, take)
                        if not sp_:
                            break
                        spots.append(sp_)
                        left -= take
                    if left <= 0:
                        break
                if left > 0:
                    unplace(spots, nid)
                    spots = []
            return spots

        # A deadline task is split before its deadline rather than booked whole after it.
        if occ is not None and not n.recurring and n.due:
            phases = [[d for d in cand_days if d <= occ], [d for d in cand_days if d > occ]]
        else:
            phases = [list(cand_days)]
        spots = []
        for days in phases:
            spots = attempt(days)
            if spots:
                break
        if not spots:
            return False
        spots.sort(key=lambda x: x[0])  # part 1 is the earliest part
        last_done[nid] = spots[-1][0].date()
        line = owner(nodes, budgets, nid)
        booked_by[line] = booked_by.get(line, 0) + n.est
        top = top_project(nodes, nid)
        booked_by[top] = booked_by.get(top, 0) + n.est
        for i, (s, e, note) in enumerate(spots):
            why = f"score {score[nid]:.0f}; {nodes[top].title} budget{why_extra}"
            if "ongoing" in n.labels and nid in done_on:
                why += f"; strength {n.score}, last {done_on[nid].day} {done_on[nid]:%b}"
            if occ is not None and not n.recurring:
                why += f"; due {occ.isoformat()}"
            if note:
                why += f"; {note}"
            options = [x for x in sorted(cands, key=rank)
                       if "ongoing" in nodes[x].labels and nodes[x].parent == n.parent] if "ongoing" in n.labels else []
            name = f"{nodes[n.parent].title.lstrip('* ')}: pick one" if len(options) > 1 else n.title
            title = name if len(spots) == 1 else f"{name} (part {i + 1} of {len(spots)})"
            blocks.append({"task_id": nid, "summary": title, "start": s, "end": e, "why": why,
                           "est": mins(s, e) if len(spots) > 1 else n.est,
                           "options": options[:cfg["top_n"]] if len(options) > 1 else []})
        return True

    # the asking goes in first, as early as there's room: it's what makes the weekend happen
    for ask in asks:
        for d in day_list:
            if used[d] + 15 <= session_cap[d] and (sp := next((c for c in cursor[d] if mins(c[0], c[1]) >= 15), None)):
                blocks.append({**ask, "start": sp[0], "end": sp[0] + timedelta(minutes=15)})
                sp[0] += timedelta(minutes=15)
                used[d] += 15
                break
    ask_min = sum(b["est"] for b in blocks if b["summary"].startswith("Arrange for "))

    # ---- 3a. routines: required chores and exercise come off the session time first
    budgets: dict[str, float] = {}
    order = cfg["routine_order"]
    routine_jobs = sorted([(nid, occ) for nid in routines for occ in occurrences(nodes[nid], start, end, {})],
                          key=lambda x: (x[1], order.index(x[0]) if x[0] in order else 99, -nodes[x[0]].score))
    for nid, occ in routine_jobs:
        n = nodes[nid]
        allowed = [d for d in day_list if d.weekday() in cfg["routine_days"][nid]]
        if "sat" in (n.recurring or "") or "sun" in (n.recurring or ""):
            window = [d for d in allowed if d == occ]
        else:
            window = [d for d in allowed if occ <= d < occ + timedelta(days=period(nid))]
            if nid in last_done:  # keep interval routines (weights) properly spaced
                window = [d for d in window if (d - last_done[nid]).days >= period(nid)]
        if not place(nid, occ, window):
            unplaced.append(nid)
    routine_minutes = sum(b["est"] for b in blocks if b["task_id"] in routines)

    # ---- 3b. project split: what's left goes to projects by Target, nudged toward the 4-week log,
    #          then down each project's tree by child Targets
    arranged_work = [b for b in arranged if top_project(nodes, b["task_id"]) != rest_node]
    arranged_min = sum(b["est"] for b in arranged_work)
    project_total = sum(session_cap.values()) - routine_minutes - ask_min + arranged_min
    projects = [p for p in nodes if p.startswith("p:") and nodes[p].target and p != rest_node]
    node_log = logged_by_node(run, start, set(cfg["routine_days"]))
    log_total = sum(log.get(p, 0) for p in projects) or 1
    share = {}
    for p in projects:
        t = nodes[p].target / 100
        actual = log.get(p, 0) / log_total
        s_ = t + cfg["log_nudge"] * cfg["coverage"] * (t - actual)
        lo, hi = cfg["nudge_clip"]
        share[p] = min(max(s_, lo * t), hi * t)
    ssum = sum(share.values())
    for p in projects:
        split(nodes, p, project_total * share[p] / ssum, budgets, node_log, cfg)

    for b in arranged_work:  # an arranged visit uses its branch's share
        for line in {owner(nodes, budgets, b["task_id"]), top_project(nodes, b["task_id"])}:
            booked_by[line] = booked_by.get(line, 0) + b["est"]

    # What a branch has already had in the last 6 days counts: a share is for the week, not for every
    # day the plan is rebuilt.
    recent: dict[str, float] = {}
    for d, minutes, kind, nid in node_rows(run):
        if nid in nodes and nid not in cfg["routine_days"] and start - timedelta(days=6) <= d <= start:
            line = owner(nodes, budgets, nid)
            recent[line] = recent.get(line, 0) + minutes

    # ---- 3c. the weekend is when the week's missed exercise gets made up
    weekend = [d for d in day_list if d.weekday() >= 5 and d.isoformat() not in cfg["special_days"]]
    for branch in cfg["weekend_push"]:
        for nid in sorted([x for x in cands if nodes[x].parent == branch and "ongoing" in nodes[x].labels], key=rank):
            line = owner(nodes, budgets, nid)
            if budgets.get(line, 0) - recent.get(line, 0) - booked_by.get(line, 0) >= nodes[nid].est / 2:
                if place(nid, None, weekend, "; making up the week's shortfall"):
                    pushed.add(nid)

    # ---- 3d. admin goes in the evening, so it's out of the way before morning. Deadlines first, then by score.
    evening_admin = sorted([nid for nid in admin if nid not in routines and not nodes[nid].recurring
                            and "ongoing" not in nodes[nid].labels and nodes[nid].est <= cfg["admin_minutes"]
                            and "daytime" not in nodes[nid].labels],
                           key=lambda x: (nodes[x].due or date.max, -score[x]))
    for d in day_list:
        left = cfg["admin_minutes"]
        for nid in [x for x in evening_admin if x not in pushed]:
            n = nodes[nid]
            if n.est > left or (n.due and n.due < d and n.due >= start):
                continue
            spot = try_place(nid, d, False, n.est, evening=True)
            if spot:
                left -= n.est
                pushed.add(nid)
                for line in {owner(nodes, budgets, nid), top_project(nodes, nid)}:
                    booked_by[line] = booked_by.get(line, 0) + n.est
                blocks.append({"task_id": nid, "summary": n.title, "start": spot[0], "end": spot[1], "est": n.est,
                               "why": f"score {score[nid]:.0f}; evening admin" + (f"; due {n.due}" if n.due else "")})

    # ---- 4. due and overdue tasks are compulsory; they draw on their own project's budget
    others = [nid for nid in cands if nid not in routines and nid not in pushed]
    forced = sorted([nid for nid in others if not nodes[nid].recurring and nodes[nid].due and nodes[nid].due <= end],
                    # tasks that can still be on time go first (earliest deadline); overdue ones follow, by score
                    key=lambda x: (0, nodes[x].due, 0) if nodes[x].due >= start else (1, start, -nodes[x].score))
    for nid in forced:
        occ = nodes[nid].due
        days_ = [d for d in day_list if d <= max(occ, start)] + [d for d in day_list if d > max(occ, start)]
        if not place(nid, occ, days_):
            unplaced.append(nid)

    # ---- 5. fill budgets: always serve the project furthest below its budget, with its best task
    pool = {p: sorted([nid for nid in others if nid not in forced and top_project(nodes, nid) == p
                       and occurrences(nodes[nid], start, end, {})], key=rank) for p in projects}
    project_budget = {p: project_total * share[p] / ssum for p in projects}

    def not_early(nid, occ):
        # a recurring task's date is when it comes round again, so it never goes in before that
        return [d for d in day_list if not nodes[nid].recurring or d >= occ]

    def line_left(nid):
        line = owner(nodes, budgets, nid)
        return budgets.get(line, 0) - booked_by.get(line, 0)

    def book(nid, why=""):
        occ = occurrences(nodes[nid], start, end, {})[0]
        return place(nid, occ, not_early(nid, occ), why)

    # Each branch gets its own share first, so a loud branch can't eat a quiet one's (see `recent` above).
    while True:
        due_share = {}
        for p in projects:
            for x in pool[p]:
                line = owner(nodes, budgets, x)
                if budgets.get(line, 0) and line_left(x) - recent.get(line, 0) >= nodes[x].est / 2:
                    due_share.setdefault(line, x)  # pool is best first
        if not due_share:
            break
        line = max(due_share, key=lambda l: (budgets[l] - booked_by.get(l, 0) - recent.get(l, 0)) / budgets[l])
        nid = due_share[line]
        pool[top_project(nodes, nid)].remove(nid)
        if not book(nid):
            unplaced.append(nid)

    # An ongoing task gets its branch's share and no more.
    for p in projects:
        pool[p] = [x for x in pool[p] if "ongoing" not in nodes[x].labels]
    while True:
        open_p = [p for p in projects if pool[p] and project_budget[p] - booked_by.get(p, 0) > cfg["min_block"]]
        if not open_p:
            break
        p = max(open_p, key=lambda x: (project_budget[x] - booked_by.get(x, 0)) / project_budget[x])
        # within the project: best task whose branch still has budget, else simply the best task
        nid = next((x for x in pool[p] if line_left(x) >= nodes[x].est / 2), pool[p][0])
        pool[p].remove(nid)
        if not book(nid):
            unplaced.append(nid)

    # ---- 6. any session time still free goes to the best remaining tasks by score
    for nid in sorted([x for p in projects for x in pool[p]], key=rank):
        if sum(session_cap.values()) - sum(used.values()) < cfg["min_block"]:
            break
        book(nid, "; spare time")
    session_total = sum(session_cap.values())

    # ---- 7. rest and family: every remaining home minute (at least the day's quota by construction)
    planned: dict[str, int] = {}  # minutes of each this week: whatever has had least goes first
    shortest = min([nodes[x].est for x in fun] or [0])

    def things_to_do(p, q):
        """Fill a slot with named things from the rest branch; the last one runs to the end of the slot."""
        out = []
        while p < q:
            fits = sorted([x for x in fun if nodes[x].est <= mins(p, q)
                           and not ("daytime" in nodes[x].labels and p.hour >= 17)],
                          key=lambda x: (planned.get(x, 0), rank(x)))
            if not fits:
                if out:
                    out[-1]["end"] = q
                elif fun:  # shorter than anything there: make a start on the shortest
                    x = min(fun, key=lambda x: (nodes[x].est, rank(x)))
                    out.append({"task_id": x, "summary": SCORE_RE.sub("", nodes[x].title), "start": p, "end": q,
                                "rest": True, "why": "the shortest thing there is, for a short gap", "or": []})
                else:
                    out.append({"task_id": "rest", "summary": "Rest and family: nothing to suggest", "start": p, "end": q,
                                "why": "Nothing in the rest branch fits this slot"})
                break
            x = fits[0]
            e = p + timedelta(minutes=nodes[x].est)
            if mins(e, q) < max(shortest, cfg["min_block"]):
                e = q
            planned[x] = planned.get(x, 0) + mins(p, e)
            if out and out[-1]["task_id"] == x:
                out[-1]["end"] = p = e
                continue
            out.append({"task_id": x, "summary": SCORE_RE.sub("", nodes[x].title), "start": p, "end": e, "rest": True,
                        "why": f"score {score[x]:.0f}; {nodes[rest_node].title.lstrip('* ')} budget", "or": fits[1:3]})
            p = e
        return out

    rest_blocks = []
    for d in day_list:
        pieces = sorted([tuple(c) for c in cursor[d] if mins(c[0], c[1]) > 0] + reserved[d])
        merged = []
        for p, q in pieces:  # adjoining rest pieces become one block
            if merged and merged[-1][1] >= p:
                merged[-1] = (merged[-1][0], max(merged[-1][1], q))
            else:
                merged.append((p, q))
        for p, q in merged:
            if mins(p, q) >= cfg["min_block"]:
                rest_blocks += things_to_do(p, q)
    fixed_blocks = [{"task_id": "routine", "summary": f.title, "start": f.start, "end": f.end, "why": f.why}
                    for d in day_list for f in fixed[d]]
    desired = sorted(blocks + arranged + rest_blocks + fixed_blocks, key=lambda b: b["start"])
    # no slot left empty: a sliver under min_block joins the block before it
    for a_, b_ in zip(desired, desired[1:]):
        gap = mins(a_["end"], b_["start"])
        if 0 < gap < cfg["min_block"] and a_["task_id"] != "routine" and a_["end"].date() == b_["start"].date():
            a_["end"] = b_["start"]

    # ---- checks
    problems = [f"JOB IN THE REST BRANCH, never booked: {nodes[x].title}. Move it to another branch" for x in jobs_in_rest]
    for nid in cands:
        n = nodes[nid]
        if n.due and not n.recurring and n.due <= end:
            bk = [b for b in blocks if b["task_id"] == nid]
            if not bk:
                problems.append(f"UNBOOKED (due {n.due}): {n.title}")
            elif bk[0]["start"].date() > n.due >= start:
                problems.append(f"LATE (due {n.due}, booked {bk[0]['start']:%a %d %b}): {n.title}")
    info = []
    for u in unplaced:
        if u in routines:
            info.append(f"No room for an occurrence of routine: {nodes[u].title}")
        elif nodes[u].due and not nodes[u].recurring:
            problems.append(f"NO SLOT (due {nodes[u].due}): {nodes[u].title}")
        else:
            info.append(f"Selected but didn't fit this week: {nodes[u].title}")
    ids = [b["task_id"] for b in blocks if b["task_id"] not in setups and not nodes[b["task_id"]].recurring and "(part " not in b["summary"]]
    if len(ids) != len(set(ids)):
        problems.append("DUPLICATE booking")
    for a, b in zip(desired, desired[1:]):
        if b["start"] < a["end"]:
            problems.append(f"OVERLAP {a['summary']} / {b['summary']}")
    for b in desired:
        if b["end"] > datetime.combine(b["start"].date(), hm(home_hours(b["start"].date(), cfg)[1])):
            problems.append(f"TOO LATE: {b['summary']}")
        if b["task_id"] == "rest":
            problems.append(f"NOTHING TO SUGGEST: {b['start']:%a %d %b %H:%M}. Add something to the rest branch")

    midnight = {d: datetime.combine(d, time.min) for d in day_list}   # the whole day, even when the run is a late one
    whole_day = {d: sum(mins(p, q) for p, q in free_spans(d, midnight[d], busy, [
        f for f in meals_and_commute(d, cfg) if not any(s < f.end and e > f.start for s, e, _ in busy)], cfg)) for d in day_list}

    # ---- report: the top-down numbers
    routine_by_project = {}
    for b in blocks:
        if b["task_id"] in routines:
            tp = top_project(nodes, b["task_id"])
            routine_by_project[tp] = routine_by_project.get(tp, 0) + b["est"]
    booked = {}
    for b in blocks + arranged:
        p = nodes[top_project(nodes, b["task_id"])].title
        booked[p] = booked.get(p, 0) + b["est"]
    rest_total = sum(mins(b["start"], b["end"]) for b in rest_blocks)
    bookable = set(cands) | set(fun) | set(setups)
    no_suggestions = [n.title for nid, n in nodes.items() if n.target
                      and not any(x in bookable for x in leaves(nodes, nid))]
    report = {
        "no_suggestions": no_suggestions,
        "rest": {"target_pct": round(100 * rest_target), "week_pct": round(100 * rest_share, 1),
                 "logged_min": round(log.get(rest_node, 0))},
        "free_minutes": total_free,
        "rest_quota_minutes": sum(rest_q.values()),
        "rest_booked_minutes": rest_total,
        "session_minutes": session_total,
        "per_day": {d.isoformat(): {"free": free[d], "rest_quota": rest_q[d], "session_cap": session_cap[d],
                                    "booked": used[d], "lunch_phone": lunch_used[d]} for d in day_list},
        "routine_minutes": routine_minutes,
        "ongoing": [{"title": nodes[n].title, "score_now": round(score[n], 1),
                     "last_done": done_on[n].isoformat() if n in done_on else None}
                    for n in sorted(cands, key=rank) if "ongoing" in nodes[n].labels],
        "project_minutes": project_total,
        "projects": {nodes[p].title: {"target_pct": nodes[p].target, "week_pct": round(100 * share[p] / ssum, 1),
                                      "budget_min": round(project_budget[p]),
                                      "booked_min": booked.get(nodes[p].title, 0) - (routine_by_project.get(p, 0))}
                     for p in projects},
    }

    # ---- diff against existing pqm blocks that haven't finished
    def iso(x):
        return x.isoformat(timespec="minutes")
    def desc(b):
        if b["task_id"] in ("rest", "routine"):
            return f"Why: {b['why']}.\npqm"
        if b.get("options"):
            lines = [f"- {SCORE_RE.sub('', nodes[x].title)} "
                     + (f"(last {done_on[x].day} {done_on[x]:%b %Y})" if x in done_on else "(none logged)") for x in b["options"]]
            return "Any of these, whoever or whatever suits:\n" + "\n".join(lines) + f"\nEstimate: {b['est']} min\npqm"
        if b.get("rest"):
            others = "; ".join(SCORE_RE.sub("", nodes[x].title) for x in b["or"])
            return (f"https://app.todoist.com/app/task/{b['task_id']}" + (f"\nOr: {others}" if others else "") + f"\nWhy: {b['why']}.\npqm")
        return f"https://app.todoist.com/app/task/{b['task_id']}\nWhy: {b['why']}.\nEstimate: {b['est']} min\npqm"
    def title(b):
        """An ongoing task is only an example of what its branch is for, so the block names the branch first."""
        n = nodes.get(b["task_id"])
        if not n or "ongoing" not in n.labels or b.get("options") or n.parent not in nodes:
            return b["summary"]
        return f"{nodes[n.parent].title.lstrip('* ')}, such as: {SCORE_RE.sub('', n.title)}"
    want = [{"summary": title(b), "start": iso(b["start"]), "end": iso(b["end"]), "description": desc(b),
             "task_id": b["task_id"]} for b in desired]
    have = [{"id": e["id"], "summary": e.get("summary", ""), "start": iso(local_dt(e["start"])),
             "end": iso(local_dt(e["end"])), "transparent": e.get("transparency") == "transparent"}
            for e in existing if local_dt(e["end"]) > now]
    k = lambda e: (e["summary"], e["start"], e["end"])
    have_by = {}
    for h in have:
        have_by.setdefault(k(h), []).append(h)
    keep, create, update = [], [], []
    leftovers = []
    for w in want:
        lst = have_by.get(k(w))
        if lst and not lst[0]["transparent"]:
            keep.append({"id": lst.pop(0)["id"], **w})
        else:
            create.append(w)
    used_ids = {x["id"] for x in keep}
    leftovers = [h for h in have if h["id"] not in used_ids]
    still = []
    for c in create:  # reuse an unmatched event with the same title: one update instead of delete + create
        m = next((h for h in leftovers if h["summary"] == c["summary"] and not h["transparent"]), None)
        if m:
            leftovers.remove(m)
            update.append({"id": m["id"], **c})
        else:
            still.append(c)
    create = still
    delete = leftovers
    report["rest_blocks_per_day"] = {d.isoformat(): sum(1 for b in rest_blocks if b["start"].date() == d) for d in day_list}
    task_ids = sorted({w["task_id"] for w in want if w["task_id"] in nodes and w["task_id"] not in fun + setups})
    # a pick-one block claims nothing about any one of its options, so it needs no check
    task_ids = [t for t in task_ids if not any(b["task_id"] == t and b.get("options") for b in blocks)]
    unreviewed = [{"id": t, "title": nodes[t].title} for t in task_ids if review.get(t, ("",))[0] != "book"]
    status = "needs_review" if unreviewed else "ok"
    if unreviewed:  # nothing may be applied until every booked task has been checked today
        keep, update, create, delete = [], [], [], []
    out = {"status": status, "unreviewed": unreviewed,
           "rejected": [{"id": t, "title": nodes[t].title if t in nodes else t, "verdict": review[t][0],
                         "evidence": review[t][1]} for t in sorted(rejected)],
           "report": report, "problems": problems, "info": info, "desired": want,
           "day_targets": day_targets(nodes, rest_node, rest_target, whole_day, desired),
           "keep": keep, "update": update, "create": create, "delete": delete}
    (run / "plan.json").write_text(json.dumps(out, indent=1, default=str))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--now", required=True, help="naive NZ wall time, e.g. 2026-11-28T16:25")
    ap.add_argument("--days", type=int, default=7)
    a = ap.parse_args()
    out = plan(Path(a.dir), datetime.fromisoformat(a.now), a.days)
    r = out["report"]
    print(f"free {r['free_minutes']} min = rest {r['rest_quota_minutes']} + routines {r['routine_minutes']}"
          f" + projects {r['project_minutes']}  (rest actually booked {r['rest_booked_minutes']})")
    for p, v in r["projects"].items():
        print(f"  {p:20s} target {v['target_pct']:>4}%  week {v['week_pct']:>5}%  budget {v['budget_min']:>4}  booked {v['booked_min']:>4}")
    for d, v in r["per_day"].items():
        print(f"  {d} free {v['free']:>3} rest {v['rest_quota']:>3} cap {v['session_cap']:>3} booked {v['booked']:>3} lunch {v['lunch_phone']}")
    print("rest and family:", r["rest"])
    print("targets with nothing to suggest:", r["no_suggestions"] or "none")
    print("rest blocks per day:", r["rest_blocks_per_day"])
    print("problems:", out["problems"] or "none")
    print("info:", out["info"])
    print("status:", out["status"])
    if out["unreviewed"]:
        print(f"UNREVIEWED ({len(out['unreviewed'])}): check each, add a row to review.tsv, run again")
        for u in out["unreviewed"]:
            print(f"  {u['id']}\t{u['title']}")
    print(f"keep {len(out['keep'])} update {len(out['update'])} create {len(out['create'])} delete {len(out['delete'])}")
    for w in out["desired"]:
        print(w["start"][5:16], w["end"][11:16], w["summary"][:78])


if __name__ == "__main__":
    main()
