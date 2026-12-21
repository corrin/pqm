"""Planner fixture tests. Run: python3 -m unittest test_planner"""
import json
import tempfile
import unittest
from datetime import date, datetime, timedelta
from pathlib import Path

from pqm_planner import DEFAULT_CONFIG, Node, current_score, plan

NOW = datetime(2026, 11, 30, 16, 0)  # a Monday; the week runs to Sun 6 Dec
WEIGHTS = "6hp8v9r483cHm8c9"  # an interval routine in DEFAULT_CONFIG["routine_days"]
TASK_COLS = ["id", "parent", "proj", "title", "labels", "due", "recurring", "est", "phone", "target", "rebound"]


def run(tasks, timelog_rows=(), events=(), review=None, config=None):
    d = Path(tempfile.mkdtemp())
    if config is not None:
        (d / "config.json").write_text(json.dumps(config))
    if review is not None:
        rows = ["id\tverdict\tevidence"] + [f"{i}\t{v}\t{e}" for i, v, e in review]
        (d / "review.tsv").write_text("\n".join(rows) + "\n")
    (d / "events.json").write_text(json.dumps({"events": list(events)}))
    (d / "projects.tsv").write_text("id\tname\ttarget\nA\tAlpha\t50\nB\tBeta\t50\n")
    lines = ["\t".join(TASK_COLS)]
    for t in tasks:
        row = {"parent": "", "labels": "", "due": "", "recurring": "", "phone": "", "target": "", "rebound": "", **t}
        lines.append("\t".join(str(row[c]) for c in TASK_COLS))
    (d / "tasks.tsv").write_text("\n".join(lines) + "\n")
    log = ["day,minutes,project_id,kind" + (",node_id" if any(len(r) > 4 for r in timelog_rows) else "")] + [",".join(map(str, r)) for r in timelog_rows]
    (d / "timelog.csv").write_text("\n".join(log) + "\n")
    return plan(d, NOW, 7)


def days_booked(out, task_id):
    return [date.fromisoformat(b["start"][:10]) for b in out["desired"] if b["task_id"] == task_id]


class PlannerTest(unittest.TestCase):
    def test_parked_task_is_never_booked(self):
        out = run([{"id": "t1", "proj": "A", "title": "[90] Parked thing", "labels": "parked", "est": 30}])
        self.assertEqual(days_booked(out, "t1"), [])

    def test_long_computer_task_waits_until_the_limit_lapses(self):
        out = run([{"id": "t1", "proj": "A", "title": "[50] Long coding", "labels": "computer", "est": 60}])
        booked = days_booked(out, "t1")
        self.assertTrue(booked, "should still be booked after the limit lapses")
        self.assertTrue(all(d > date(2026, 12, 5) for d in booked), booked)

    def test_high_score_computer_task_is_booked_during_the_limit(self):
        out = run([{"id": "t1", "proj": "A", "title": "[85] Urgent release", "labels": "computer", "est": 60}])
        self.assertTrue(any(d <= date(2026, 12, 5) for d in days_booked(out, "t1")))

    def test_short_computer_task_is_booked_during_the_limit(self):
        out = run([{"id": "t1", "proj": "A", "title": "[50] Quick email", "labels": "computer", "est": 15}])
        self.assertTrue(any(d <= date(2026, 12, 5) for d in days_booked(out, "t1")))

    def test_log_matches_by_project_id_and_ignores_rest(self):
        tasks = [{"id": "a1", "proj": "A", "title": "[50] A work", "est": 30},
                 {"id": "b1", "proj": "B", "title": "[50] B work", "est": 30}]
        out = run(tasks, [("2026-11-20", 600, "A", "work"), ("2026-11-21", 600, "B", "rest")])
        p = out["report"]["projects"]
        # A is over its target in the log and B logged only rest, so B is boosted.
        self.assertGreater(p["Beta"]["week_pct"], p["Alpha"]["week_pct"])

    def test_interval_routine_waits_for_its_future_due_date(self):
        # done yesterday, so next due Thu 3 Dec: nothing before then, then every 3 days
        out = run([{"id": WEIGHTS, "proj": "A", "title": "[52] Weights", "due": "2026-12-03",
                    "recurring": "every! 3 days", "est": 60}])
        booked = days_booked(out, WEIGHTS)
        self.assertTrue(booked)
        self.assertTrue(all(d >= date(2026, 12, 3) for d in booked), booked)

    def test_overdue_interval_routine_still_starts_today(self):
        out = run([{"id": WEIGHTS, "proj": "A", "title": "[52] Weights", "due": "2026-10-29",
                    "recurring": "every! 3 days", "est": 60}])
        self.assertIn(date(2026, 11, 30), days_booked(out, WEIGHTS))

    def linked_event(self, start, end):
        return {"id": "e1", "status": "confirmed", "summary": "Shop",
                "description": "https://app.todoist.com/app/task/t1",
                "start": {"dateTime": start}, "end": {"dateTime": end}}

    def test_past_linked_event_does_not_count_as_booked(self):
        task = {"id": "t1", "proj": "A", "title": "[90] Shop", "est": 30, "due": "2026-11-30"}
        out = run([task], events=[self.linked_event("2026-11-28T16:00:00+13:00", "2026-11-28T17:00:00+13:00")])
        self.assertTrue(days_booked(out, "t1"))

    def test_future_linked_event_counts_as_booked(self):
        task = {"id": "t1", "proj": "A", "title": "[90] Shop", "est": 30, "due": "2026-11-30"}
        out = run([task], events=[self.linked_event("2026-12-01T18:00:00+13:00", "2026-12-01T19:00:00+13:00")])
        self.assertEqual(days_booked(out, "t1"), [])

    def test_no_log_keeps_targets(self):
        tasks = [{"id": "a1", "proj": "A", "title": "[50] A work", "est": 30}]
        p = run(tasks)["report"]["projects"]
        self.assertEqual(p["Alpha"]["week_pct"], p["Beta"]["week_pct"])

    def test_task_with_a_set_time_is_booked_then_and_replaces_lunch(self):
        # A Saturday collection slot (Sat 5 Dec, leave 11:00, back 13:00): booked at that time, not
        # wherever the day has room, and the weekend lunch it overlaps is dropped.
        task = {"id": "t1", "proj": "A", "title": "[50] Collect order", "est": 120, "due": "2026-12-05T11:00"}
        out = run([task])
        mine = [b for b in out["desired"] if b["task_id"] == "t1"]
        self.assertEqual([(b["start"], b["end"]) for b in mine], [("2026-12-05T11:00", "2026-12-05T13:00")])
        day = [b for b in out["desired"] if b["start"].startswith("2026-12-05")]
        self.assertNotIn("Lunch", [b["summary"] for b in day])
        for a, b in zip(day, day[1:]):
            self.assertLessEqual(a["end"], b["start"], (a, b))


def ongoing(i, strength, parent="F", **kw):
    return {"id": i, "parent": parent, "proj": "A", "title": f"[{strength}] {i}", "labels": "ongoing", "est": 15, **kw}


# a quiet branch next to a loud one with far more, higher-scored work than fits
FRIENDS = {"id": "F", "proj": "A", "title": "* Friends", "est": "", "target": 30}
LOUD = [{"id": "H", "proj": "A", "title": "* House", "est": "", "target": 70}] + [
    {"id": f"w{i}", "parent": "H", "proj": "A", "title": f"[90] Loud {i}", "est": 60} for i in range(40)]


class RecencyTest(unittest.TestCase):
    def score(self, strength, days, rebound=None):
        nodes = {"b": Node("b", "p:A", "* B", None, set(), None, None, 0, False, None, rebound=rebound),
                 "x": Node("x", "b", "x", strength, {"ongoing"}, None, None, 15, False, None)}
        last = None if days is None else date(2026, 11, 30) - timedelta(days=days)
        return current_score(nodes, "x", last, date(2026, 11, 30), DEFAULT_CONFIG)

    def test_weak_and_recent_is_very_low_strong_and_recent_is_low(self):
        self.assertLess(self.score(20, 0), 5)
        self.assertGreater(self.score(80, 0), self.score(20, 0))
        self.assertLess(self.score(80, 0), 20)

    def test_strong_rebounds_faster(self):
        recovered = lambda s: self.score(s, 14) / s
        self.assertGreater(recovered(80), recovered(40))
        self.assertGreater(recovered(40), recovered(20))

    def test_score_returns_to_strength(self):
        self.assertAlmostEqual(self.score(60, 730), 60, delta=0.5)
        self.assertEqual(self.score(60, None), 60)

    def test_time_together_lowers_now_and_raises_later(self):
        nodes = {"x": Node("x", "p:A", "x", 40, {"ongoing"}, None, None, 15, False, None)}
        at = lambda days, hours: current_score(nodes, "x", date(2026, 11, 30) - timedelta(days=days),
                                               date(2026, 11, 30), DEFAULT_CONFIG, hours)
        self.assertLess(at(0, 5), current_score(nodes, "x", None, date(2026, 11, 30), DEFAULT_CONFIG))
        self.assertGreater(at(200, 5), at(200, 0))
        self.assertLessEqual(at(3650, 5000), DEFAULT_CONFIG["strength_max"])

    def test_a_job_has_no_recency(self):
        nodes = {"x": Node("x", "p:A", "x", 50, set(), None, None, 15, False, None)}
        self.assertEqual(current_score(nodes, "x", date(2026, 11, 30), date(2026, 11, 30), DEFAULT_CONFIG), 50)


class OngoingTest(unittest.TestCase):
    def names(self, out, ids):
        return [b["task_id"] for b in out["desired"] if b["task_id"] in ids]

    def go(self, tasks, contacts=()):
        return run(LOUD + tasks, [(d, 5, "A", k, f"task:{i}") for i, d, k in contacts])

    def test_recent_contact_puts_someone_else_first(self):
        fr = [FRIENDS, ongoing("Kevin", 50), ongoing("Harkanwal", 45)]
        self.assertEqual(self.names(self.go(fr), ("Kevin", "Harkanwal"))[0], "Kevin")
        out = self.go(fr, [("Kevin", "2026-11-22", "rest"), ("Harkanwal", "2026-09-01", "work")])
        self.assertEqual(self.names(out, ("Kevin", "Harkanwal"))[0], "Harkanwal")

    def test_recent_does_not_mean_ruled_out(self):
        out = self.go([FRIENDS, ongoing("Kevin", 50)], [("Kevin", "2026-11-23", "rest")])
        self.assertEqual(self.names(out, ("Kevin",)), ["Kevin"])

    def test_yesterdays_bike_ride_gives_way_to_weights(self):
        ex = {**FRIENDS, "id": "F", "title": "* Exercise", "rebound": 3}
        out = self.go([ex, ongoing("bike", 60), ongoing("weights", 50)],
                      [("bike", "2026-11-23", "rest"), ("weights", "2026-11-19", "rest")])
        self.assertTrue(self.names(out, ("bike", "weights")))
        near = {n: current_score({"F": Node("F", "p:A", "", None, set(), None, None, 0, False, None, rebound=3),
                                  n: Node(n, "F", n, s, {"ongoing"}, None, None, 15, False, None)}, n,
                                 date(2026, 11, 30) - timedelta(days=d), date(2026, 11, 30), DEFAULT_CONFIG)
                for n, s, d in (("bike", 60, 1), ("weights", 50, 4))}
        self.assertGreater(near["weights"], near["bike"])

    def test_quiet_branch_keeps_its_share_whatever_the_scores(self):
        self.assertTrue(self.names(self.go([FRIENDS, ongoing("Kevin", 10)]), ("Kevin",)))

    def test_share_is_weekly_not_daily(self):
        fr = [FRIENDS] + [ongoing(n, 40) for n in ("Kevin", "Harkanwal", "Victoria")]
        ids = ("Kevin", "Harkanwal", "Victoria")
        before = self.names(self.go(fr), ids)
        out = run(LOUD + fr, [("2026-11-30", 500, "A", "work", "task:Kevin")])  # far more than the week's share
        self.assertTrue(before)
        self.assertEqual(self.names(out, ids), [])

    def test_everyone_comes_round_and_the_close_ones_more_often(self):
        # A year, one contact a week, always whoever scores highest that day.
        strength = {"best": 80, "good": 55, **{f"ok{i}": 35 for i in range(8)}}
        nodes = {n: Node(n, "p:A", n, s, {"ongoing"}, None, None, 15, False, None) for n, s in strength.items()}
        last, seen = {}, dict.fromkeys(strength, 0)
        for k in range(0, 364, 7):
            day = date(2027, 1, 1) + timedelta(days=k)
            pick = max(nodes, key=lambda n: current_score(nodes, n, last.get(n), day, DEFAULT_CONFIG))
            last[pick] = day
            seen[pick] += 1
        self.assertGreater(min(seen.values()), 0, seen)
        self.assertGreater(seen["best"], seen["good"], seen)
        self.assertGreater(seen["good"], max(seen[f"ok{i}"] for i in range(8)), seen)


class PickOneTest(unittest.TestCase):
    def test_block_lists_everyone_in_order_and_needs_no_review(self):
        fr = [FRIENDS] + [ongoing(f"f{i}", 40 + i) for i in range(12)]
        out = run(LOUD + fr, [("2026-11-20", 5, "A", "work", "task:f11")])
        b = next(b for b in out["desired"] if b["summary"] == "Friends: pick one")
        lines = [l for l in b["description"].splitlines() if l.startswith("- ")]
        self.assertEqual(len(lines), 12)
        self.assertEqual(lines[0], "- f10 (none logged)")
        self.assertEqual(lines[-1], "- f11 (last 20 Nov 2026)")  # recent: sorted last, not left out
        self.assertEqual(b["description"].splitlines()[-1], "pqm")
        self.assertFalse([u for u in out["unreviewed"] if u["id"].startswith("f")])

    def test_a_single_ongoing_task_is_just_itself(self):
        out = run(LOUD + [FRIENDS, ongoing("Kevin", 40)])
        self.assertIn("[40] Kevin", [b["summary"] for b in out["desired"]])


class ScoreOnlySortsTest(unittest.TestCase):
    def test_a_low_score_is_booked_when_there_is_room(self):
        out = run([{"id": "t1", "proj": "A", "title": "[3] Someday", "est": 30}])
        self.assertTrue(days_booked(out, "t1"))

    def test_a_low_score_comes_after_a_high_one(self):
        out = run([{"id": "lo", "proj": "A", "title": "[3] Someday", "est": 30},
                   {"id": "hi", "proj": "A", "title": "[60] Now", "est": 30}])
        order = [b["task_id"] for b in out["desired"] if b["task_id"] in ("lo", "hi")]
        self.assertEqual(order, ["hi", "lo"])


class BranchNudgeTest(unittest.TestCase):
    def test_branch_under_its_target_gets_more_than_one_over_it(self):
        # equal targets, 30-min tasks: X had all the logged time, so Y should get more of the week
        tasks = [{"id": b, "proj": "A", "title": f"* {b}", "est": "", "target": 50} for b in "XY"]
        tasks += [{"id": f"{b}{i}", "parent": b, "proj": "A", "title": f"[{60 if b == 'X' else 50}] {b}{i}", "est": 30}
                  for b in "XY" for i in range(40)]
        tasks += [{"id": f"b{i}", "proj": "B", "title": f"[60] B{i}", "est": 30} for i in range(60)]
        out = run(tasks, [("2026-11-20", 600, "A", "work", "task:X1")])
        n = lambda b: len({x["task_id"] for x in out["desired"] if x["task_id"][0] == b and x["task_id"] != "routine"})
        self.assertGreater(n("Y"), n("X"))

    def test_old_timelog_without_node_ids_still_works(self):
        out = run([{"id": "a1", "proj": "A", "title": "[50] A", "est": 30}], [("2026-11-20", 60, "A", "work")])
        self.assertTrue(days_booked(out, "a1"))


class RecurringDateTest(unittest.TestCase):
    def test_recurring_task_is_not_booked_before_its_date(self):
        out = run([{"id": "t1", "proj": "A", "title": "[35] Dinner", "due": "2026-12-04",
                    "recurring": "every! 3 months", "est": 30}])
        self.assertTrue(days_booked(out, "t1"))
        self.assertTrue(all(d >= date(2026, 12, 4) for d in days_booked(out, "t1")))


class ReviewGateTest(unittest.TestCase):
    T1 = {"id": "t1", "proj": "A", "title": "[60] Reply to Kiwibank", "est": 30}
    T2 = {"id": "t2", "proj": "A", "title": "[55] Fix the old company's website", "est": 30}

    def test_unreviewed_tasks_block_the_whole_plan(self):
        out = run([self.T1, self.T2])
        self.assertEqual(out["status"], "needs_review")
        self.assertEqual({u["id"] for u in out["unreviewed"]}, {"t1", "t2"})
        self.assertEqual(out["create"] + out["update"] + out["delete"] + out["keep"], [])

    def test_rejected_task_is_never_booked(self):
        out = run([self.T1, self.T2], review=[("t1", "book", "no reply to Kiwibank in sent mail"),
                                              ("t2", "not-mine", "formerly_mine: MSM")])
        self.assertEqual(out["status"], "ok")
        self.assertEqual(days_booked(out, "t2"), [])
        self.assertTrue(days_booked(out, "t1"))
        self.assertTrue(out["create"])
        self.assertEqual([r["id"] for r in out["rejected"]], ["t2"])

    def test_done_timed_task_is_not_booked(self):
        t = {"id": "t3", "proj": "A", "title": "[50] Collect order", "est": 60, "due": "2026-12-05T11:00:00"}
        out = run([t], review=[("t3", "done", "collected Thu, IKEA receipt")])
        self.assertEqual(days_booked(out, "t3"), [])
        self.assertEqual(out["status"], "ok")

    def test_review_needs_a_known_verdict_and_evidence(self):
        with self.assertRaises(ValueError):
            run([self.T1], review=[("t1", "maybe", "unsure")])
        with self.assertRaises(ValueError):
            run([self.T1], review=[("t1", "book", "")])

    def test_public_holiday_is_rest_all_day(self):
        # Wed 2 Dec as a public holiday: no task, meal or lunch-slot blocks, only rest.
        tasks = [{"id": f"t{i}", "proj": "A", "title": f"[60] Job {i}", "est": 60, "phone": "1"} for i in range(12)]
        tasks.append({"id": WEIGHTS, "proj": "B", "title": "[52] Weights", "due": "2026-12-02",
                      "recurring": "every! 3 days", "est": 60})
        review = [(t["id"], "book", "checked") for t in tasks]
        out = run(tasks, review=review, config={"holidays": ["2026-12-02"]})
        that_day = [b for b in out["desired"] if b["start"].startswith("2026-12-02")]
        self.assertTrue(that_day)
        self.assertEqual({b["task_id"] for b in that_day}, {"rest"}, that_day)
        self.assertEqual(that_day[0]["start"][11:16], "08:30")
        self.assertTrue(any(b["task_id"].startswith("t") for b in out["desired"]),
                        "other days still get tasks")
        self.assertEqual(out["status"], "ok")

    def test_public_holiday_does_not_cut_other_days_rest(self):
        tasks = [{"id": f"t{i}", "proj": "A", "title": f"[60] Job {i}", "est": 60} for i in range(30)]
        review = [(t["id"], "book", "checked") for t in tasks]
        plain = run(tasks, review=review)["report"]["per_day"]
        hol = run(tasks, review=review, config={"holidays": ["2026-12-02"]})["report"]["per_day"]
        for d in ("2026-12-05", "2026-12-06"):  # the weekend keeps (about) its rest; 5-min rounding aside
            self.assertGreaterEqual(hol[d]["rest_quota"], plain[d]["rest_quota"] - 10, d)

    def test_split_task_is_done_before_its_deadline_in_order(self):
        # Monday evening has 120 min left in two gaps; the task due Tuesday must be split
        # into Monday's gaps, not booked whole on Saturday, and part 1 must come first.
        tasks = [{"id": "t1", "proj": "A", "title": "[90] Short", "est": 45, "due": "2026-11-30"},
                 {"id": "t2", "proj": "A", "title": "[80] Long", "est": 120, "due": "2026-12-01"}]
        out = run(tasks, review=[("t1", "book", "checked"), ("t2", "book", "checked")])
        parts = sorted((b for b in out["desired"] if b["task_id"] == "t2"), key=lambda b: b["start"])
        self.assertTrue(parts)
        self.assertTrue(all(b["start"] < "2026-12-02" for b in parts), parts)
        if len(parts) > 1:
            for i, b in enumerate(parts):
                self.assertTrue(b["summary"].endswith(f"(part {i + 1} of {len(parts)})"), parts)


if __name__ == "__main__":
    unittest.main()
