"""Planner fixture tests. Run: python3 -m unittest test_planner"""
import json
import tempfile
import unittest
from datetime import date, datetime
from pathlib import Path

from pqm_planner import plan

NOW = datetime(2026, 11, 30, 16, 0)  # a Monday; the week runs to Sun 6 Dec
WEIGHTS = "6hp8v9r483cHm8c9"  # an interval routine in DEFAULT_CONFIG["routine_days"]
TASK_COLS = ["id", "parent", "proj", "title", "labels", "due", "recurring", "est", "phone", "target"]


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
        row = {"parent": "", "labels": "", "due": "", "recurring": "", "phone": "", "target": "", **t}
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


FRIENDS_HEADER = {"id": "F", "proj": "A", "title": "* Friends", "est": "", "target": 30}
HOUSE_HEADER = {"id": "H", "proj": "A", "title": "* House", "est": "", "target": 70}


def friend(i, score=40, **kw):
    return {"id": i, "parent": "F", "proj": "A", "title": f"[{score}] {i}", "labels": "friend", "est": 15, **kw}


class FriendTest(unittest.TestCase):
    NAMES = ("Kevin", "Harkanwal", "Victoria")
    # plenty of louder work, so friends only get in if their share is protected
    BUSY = [FRIENDS_HEADER, HOUSE_HEADER] + [
        {"id": f"w{i}", "parent": "H", "proj": "A", "title": f"[90] Loud {i}", "est": 60} for i in range(40)]

    def run_friends(self, friends, contacts=(), events=(), **kw):
        rows = [(day, 5, "A", kind, f"task:{who}") for who, day, kind in contacts]
        return run(self.BUSY + friends, rows, events=events, **kw)

    def booked(self, out):
        return [b["task_id"] for b in out["desired"] if b["task_id"] in self.NAMES]

    def test_recent_contact_hands_over_to_someone_else(self):
        fr = [friend(n) for n in self.NAMES]
        old = [("Harkanwal", "2026-09-01", "work"), ("Victoria", "2026-10-01", "work")]
        before = self.run_friends(fr, old + [("Kevin", "2026-08-01", "work")])
        self.assertEqual(self.booked(before)[0], "Kevin")
        after = self.run_friends(fr, old + [("Kevin", "2026-11-23", "rest")])
        self.assertEqual(self.booked(after)[0], "Harkanwal")

    def test_recent_contact_does_not_rule_a_close_friend_out(self):
        fr = [friend("Kevin", 75), friend("Harkanwal"), friend("Victoria")]
        out = self.run_friends(fr, [("Kevin", "2026-11-22", "rest")])
        self.assertEqual(self.booked(out)[0], "Kevin")

    def test_friends_get_in_despite_louder_work_low_scores_and_dates(self):
        out = self.run_friends([friend("Kevin", 10, due="2027-02-09", recurring="every! 3 months")])
        self.assertEqual(self.booked(out), ["Kevin"])

    def test_each_friend_at_most_once_and_on_different_days(self):
        out = self.run_friends([friend(n) for n in self.NAMES])
        days = [b["start"][:10] for b in out["desired"] if b["task_id"] in self.NAMES]
        self.assertTrue(days)
        self.assertEqual(len(days), len(set(days)))
        self.assertEqual(len(self.booked(out)), len(set(self.booked(out))))

    def test_contact_today_means_not_another_one_tomorrow(self):
        # one a week: after a contact today the next offer waits, it doesn't come every day
        cfg = {"rest_share": 0.9}
        out = self.run_friends([friend(n) for n in self.NAMES], [("Kevin", "2026-11-30", "work")], config=cfg)
        self.assertNotIn("2026-12-01", [b["start"][:10] for b in out["desired"] if b["task_id"] in self.NAMES])

    def test_someone_passed_over_gives_way(self):
        ev = [{"id": f"e{i}", "status": "confirmed", "summary": "Kevin",
               "description": "https://app.todoist.com/app/task/Kevin\nWhy: x.\npqm",
               "start": {"dateTime": f"2026-11-{i}T12:30:00+13:00"}, "end": {"dateTime": f"2026-11-{i}T12:45:00+13:00"}}
              for i in (28, 29)]
        out = self.run_friends([friend("Kevin", 45), friend("Harkanwal")], events=ev)
        self.assertEqual(self.booked(out)[0], "Harkanwal")

    def test_waiting_friend_is_not_booked(self):
        out = self.run_friends([friend("Kevin", labels="friend,waiting")])
        self.assertEqual(self.booked(out), [])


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
