"""Planner fixture tests. Run: python3 -m unittest test_planner"""
import json
import tempfile
import unittest
from datetime import date, datetime, timedelta
from pathlib import Path

from pqm_planner import DEFAULT_CONFIG, Node, current_score, plan

NOW = datetime(2026, 11, 30, 16, 0)  # a Monday; the week runs to Sun 6 Dec
WEIGHTS = "exercise-task"
TASK_COLS = ["id", "parent", "proj", "title", "labels", "due", "recurring", "est", "phone", "target", "rebound"]


def run(tasks, timelog_rows=(), events=(), review=None, config=None):
    d = Path(tempfile.mkdtemp())
    fixture = dict(rest_branch="rest-branch", routine_days={WEIGHTS: list(range(7))},
                   cooking_weekdays=[3, 4], home_first=["Break", 45],
                   computer_limit=dict(until="2026-12-05", max_minutes=15, min_score=80))
    (d / "config.json").write_text(json.dumps({**fixture, **(config or {})}))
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
    def test_light_work_is_short_jobs_only(self):
        """On leave, work projects get only small jobs: no block over an hour, at most an hour a day."""
        cfg = {"light_work": {"until": "2026-12-06", "projects": ["A"], "max_minutes": 60, "per_day": 60}}
        tasks = [{"id": "a1", "proj": "A", "title": "[80] Big work job", "est": 180},
                 {"id": "a2", "proj": "A", "title": "[70] Medium work job", "est": 75},
                 {"id": "b1", "proj": "B", "title": "[50] Hobby", "est": 180}]
        out = run(tasks, config=cfg)
        work = [b for b in out["desired"] if b["task_id"] in ("a1", "a2")]
        self.assertTrue(work, "light work is still booked, not parked")
        per_day = {}
        for b in work:
            length = (datetime.fromisoformat(b["end"]) - datetime.fromisoformat(b["start"])).total_seconds() / 60
            self.assertLessEqual(length, 60, b)
            per_day[b["start"][:10]] = per_day.get(b["start"][:10], 0) + length
        self.assertTrue(all(v <= 60 for v in per_day.values()), per_day)
        self.assertTrue(days_booked(out, "a2"), "a 75-minute job still fits in parts")

    def test_parked_task_is_never_booked(self):
        out = run([{"id": "t1", "proj": "A", "title": "[90] Parked thing", "labels": "parked", "est": 30}])
        self.assertEqual(days_booked(out, "t1"), [])

    def test_parked_hobby_keeps_history_and_blocks_every_child(self):
        tasks = [
            dict(id="game", proj="A", title="[12] Game", labels="hobby,parked", est=120),
            dict(id="part", proj="A", parent="game", title="* Prototype", est=0),
            dict(id="rules", proj="A", parent="part", title="[80] Rules", est=30),
            dict(id="play", proj="A", parent="game", title="[80] Playtest", due="2026-12-01T12:00", est=30),
            dict(id="sim", proj="A", title="[12] Simulator", labels="hobby", est=60),
            dict(id="other", proj="B", title="[50] Other", labels="parked", est=15)]
        out = run(tasks, [("2026-11-22", 20, "A", "work", "task:rules")])
        self.assertEqual(out["report"]["hobbies"], [
            dict(id="game", title="Game", parked=True, last_worked="2026-11-22"),
            dict(id="sim", title="Simulator", parked=False, last_worked=None)])
        for key in ("game", "rules", "play"):
            self.assertFalse(days_booked(out, key))
        self.assertTrue(days_booked(out, "sim"))
        tasks[0]["labels"] = "hobby"
        self.assertTrue(days_booked(run(tasks), "play"))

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

    def test_log_matches_by_project_id(self):
        tasks = [{"id": "a1", "proj": "A", "title": "[50] A work", "est": 30},
                 {"id": "b1", "proj": "B", "title": "[50] B work", "est": 30}]
        out = run(tasks, [("2026-11-20", 600, "A", "work"), ("2026-11-21", 60, "B", "work")])
        p = out["report"]["projects"]
        # A is over its target in the log, so B is boosted.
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


REST = "rest-branch"
FUN = [{"id": REST, "proj": "A", "title": "* Rest & family", "est": "", "target": 30}] + [
    ongoing("film", 50, REST, est=120), ongoing("go", 50, REST, est=60), ongoing("crossword", 45, REST, est=30),
    ongoing("beach", 40, REST, est=90, labels="ongoing,daytime")]
JOBS = [{"id": f"j{i}", "proj": "AB"[i % 2], "title": f"[60] Job {i}", "est": 60} for i in range(60)]


class RestTest(unittest.TestCase):
    ids = {"film", "go", "crossword", "beach"}

    def go(self, tasks, log=(), **config):
        return run(tasks, log, config=config or None, review=[(t["id"], "book", "ok") for t in tasks])

    def fun_blocks(self, out):
        return [b for b in out["desired"] if b["task_id"] in self.ids]

    def test_every_minute_at_home_has_something_named_in_it(self):
        for jobs in (JOBS, []):
            out = self.go(FUN + jobs)
            self.assertEqual(out["problems"], [])
            self.assertFalse([b for b in out["desired"] if b["task_id"] == "rest"])
            for day in ("2026-12-02", "2026-12-05", "2026-12-06"):
                bs = [b for b in out["desired"] if b["start"].startswith(day)]
                self.assertEqual(bs[-1]["end"][11:], "22:00" if day > "2026-12-04" else "21:30")
                home = [b for b in bs if b["start"][11:] >= "17:00" or day > "2026-12-04"]
                for a, b in zip(home, home[1:]):
                    self.assertEqual(a["end"], b["start"], day)

    def test_activities_vary_and_daytime_ones_stay_in_the_day(self):
        out = self.go(FUN)
        self.assertEqual({b["task_id"] for b in self.fun_blocks(out)}, self.ids)
        self.assertTrue(all(b["start"][11:] < "17:00" for b in self.fun_blocks(out) if b["task_id"] == "beach"))

    def test_rest_is_tracked_over_and_under(self):
        log = lambda rest, work: [("2026-11-20", rest, "A", "rest", "task:film"), ("2026-11-20", work, "A", "work", "task:x")]
        pct = lambda l: self.go(FUN + JOBS, l)["report"]["rest"]["week_pct"]
        self.assertEqual(pct([]), 30)  # nothing logged is unknown, not zero
        self.assertLess(pct(log(600, 600)), 30)
        self.assertGreater(pct(log(60, 1200)), 30)

    def test_rest_branch_does_not_use_up_its_project(self):
        p = self.go(FUN + JOBS, [("2026-11-20", 600, "A", "rest", "task:film")])["report"]["projects"]
        self.assertEqual(p["Alpha"]["week_pct"], p["Beta"]["week_pct"])

    def test_time_with_friends_counts_toward_friendships(self):
        base = LOUD + [FRIENDS, ongoing("Alex", 50)]
        some = [("2026-11-10", 300, "A", "work", "task:w1")]
        few, many = (run(base, some + x) for x in ([], [("2026-11-10", 900, "A", "rest", "task:Alex")]))
        n = lambda o: sum(b["task_id"] == "Alex" for b in o["desired"])
        self.assertGreaterEqual(n(few), n(many))
        p = self.go(JOBS, [("2026-11-10", 900, "A", "rest", "task:zz"), ("2026-11-10", 100, "B", "work", "task:zz")])
        self.assertLess(p["report"]["projects"]["Alpha"]["week_pct"], p["report"]["projects"]["Beta"]["week_pct"])

    def test_target_with_nothing_to_suggest_is_reported(self):
        out = self.go(FUN + [{"id": "E", "proj": "A", "title": "* Empty", "est": "", "target": 20}] + JOBS)
        self.assertIn("* Empty", out["report"]["no_suggestions"])

    def test_each_day_says_what_every_target_comes_to_and_what_is_booked(self):
        ex = {"id": "EX", "proj": "A", "title": "* Exercise", "est": "", "target": 25}
        other = {"id": "OT", "proj": "A", "title": "* Other", "est": "", "target": 75}
        out = self.go(FUN + [ex, other, {"id": "o1", "parent": "OT", "proj": "A", "title": "[50] A job", "est": 60}], days_off=[["2026-11-30", "2026-12-06"]])
        day = {r["todoist_id"]: r for r in out["day_targets"] if r["day"] == "2026-12-01"}
        whole = day["A"]["target_min"] + day["B"]["target_min"] + day[REST]["target_min"]
        self.assertAlmostEqual(day[REST]["target_min"] / whole, 0.3, places=1)
        self.assertAlmostEqual(day["EX"]["target_min"], day["A"]["target_min"] / 4, delta=1)
        self.assertEqual((day["EX"]["booked_min"], day["EX"]["name"]), (0, "Exercise"))
        self.assertEqual(sum(r["booked_min"] for r in out["day_targets"] if r["todoist_id"] == "OT"), 60)

    def test_a_block_names_the_goal_and_gives_an_example(self):
        titles = {b["summary"] for b in self.fun_blocks(self.go(FUN))}
        self.assertTrue(titles and all(x.startswith("Rest & family, such as: ") for x in titles), titles)

    def test_leave_and_holidays_are_planned_as_days_off(self):
        out = self.go(FUN + JOBS, days_off=[["2026-12-01", "2026-12-01"]], holidays=["2026-12-02"])
        first = lambda d: min(b["start"][11:] for b in out["desired"] if b["start"].startswith(d))
        self.assertEqual((first("2026-12-01"), first("2026-12-02")), ("07:00", "08:30"))
        for d in ("2026-12-01", "2026-12-02"):
            day = [b for b in out["desired"] if b["start"].startswith(d)]
            self.assertTrue(any(b["task_id"].startswith("j") for b in day), d)
            self.assertNotIn("Bike home from work", [b["summary"] for b in day])

    def test_a_special_day_has_only_itself(self):
        out = self.go(FUN + JOBS, special_days={"2026-12-02": "Christmas Day"})
        self.assertEqual([b["summary"] for b in out["desired"] if b["start"].startswith("2026-12-02")], ["Christmas Day"])

    SEE = {"id": "see", "parent": "F", "proj": "A", "title": "[60] See a friend", "labels": "ongoing,setup", "est": 150}

    def test_a_weekend_visit_is_arranged_days_before(self):
        out = self.go(FUN + JOBS + [FRIENDS, self.SEE, ongoing("Chris", 60), ongoing("Alex", 50)])
        ask, visit = [b for b in out["desired"] if b["task_id"] == "see"]
        self.assertEqual(ask["start"][:10], "2026-11-30")
        self.assertIn("Chris", ask["description"])
        self.assertEqual((visit["start"], visit["end"]), ("2026-12-05T14:00", "2026-12-05T16:30"))
        self.assertEqual((out["problems"], out["status"]), ([], "ok"))

    def test_no_visit_when_friends_are_over_target(self):
        log = [("2026-11-21", 600, "A", "rest", "task:Chris"), ("2026-11-21", 600, "B", "work", "task:x")]
        out = self.go(FUN + JOBS + [FRIENDS, self.SEE, ongoing("Chris", 60)], log)
        self.assertFalse([b for b in out["desired"] if b["task_id"] == "see"])

    def test_one_long_activity_does_not_repeat_all_week(self):
        out = self.go(FUN + JOBS)
        self.assertLessEqual(sum(b["task_id"] == "film" for b in out["desired"]), 2)

    def test_a_work_day_at_home_starts_at_five(self):
        out = self.go(FUN + JOBS)
        at = lambda d: {b["summary"]: (b["start"][11:], b["end"][11:]) for b in out["desired"] if b["start"].startswith(d)}
        self.assertEqual(at("2026-12-01")["Break"], ("17:00", "17:45"))
        thursday = at("2026-12-03")
        self.assertEqual(thursday["Cook dinner (Thursday cooking night)"], ("17:00", "18:15"))
        self.assertEqual(thursday["Dinner and cleanup"][1], "19:00")

    def test_an_all_day_reminder_does_not_empty_the_day(self):
        ev = {"id": "x", "summary": "Flea treatment", "start": {"date": "2026-12-06"}, "end": {"date": "2026-12-07"}}
        day = lambda **c: [b for b in run(FUN + JOBS, events=[ev], config=c)["desired"]
                           if b["start"].startswith("2026-12-06") and b["start"][11:] < "17:00"]
        self.assertTrue(day())
        self.assertFalse([b for b in day(away_dates=["2026-12-06"]) if b["start"][11:] >= "09:00"])

    def test_missed_exercise_goes_on_the_weekend(self):
        ex = {"id": "EX", "proj": "A", "title": "* Exercise", "est": "", "target": 25}
        tasks = FUN + JOBS + [ex, ongoing("ride", 55, "EX", est=90, labels="ongoing,daytime")]
        out = self.go(tasks, weekend_push=["EX"])
        self.assertTrue(all(b["start"][11:] < "17:00" for b in out["desired"] if b["task_id"] == "ride"))
        self.assertEqual({d.weekday() >= 5 for d in days_booked(out, "ride")}, {True})
        done = self.go(tasks, [("2026-11-28", 300, "A", "work", "task:ride")], weekend_push=["EX"])
        self.assertEqual(days_booked(done, "ride"), [])

    def test_admin_goes_in_the_evening_never_the_morning(self):
        adm = {"id": "ADM", "proj": "A", "title": "* Life admin", "est": "", "target": 10}
        jobs = [{"id": f"adm{i}", "parent": "ADM", "proj": "A", "title": f"[{50 - i}] Form {i}", "est": e} for i, e in enumerate([15, 10, 20, 60])]
        out = self.go(FUN + JOBS + [adm] + jobs, admin_branches=["ADM"], days_off=[["2026-12-01", "2026-12-03"]])
        when = {b["task_id"]: b["start"] for b in out["desired"] if b["task_id"].startswith("adm")}
        self.assertTrue({"adm0", "adm1", "adm2"} <= set(when), when)
        self.assertTrue(all(when[k][11:] >= "19:00" for k in ("adm0", "adm1", "adm2")), when)
        self.assertGreaterEqual(when.get("adm3", "T12:00")[-5:], "12:00")
        self.assertEqual(out["problems"], [])

    def test_the_less_is_known_the_less_the_log_moves_things(self):
        log = [("2026-11-20", 600, "A", "work")]
        week = lambda c: self.go(JOBS, log, coverage=c)["report"]["projects"]["Beta"]["week_pct"]
        self.assertEqual(week(0), 50)
        self.assertGreater(week(1), week(.2))
        self.assertGreater(week(.2), 50)

    def test_a_job_in_the_rest_branch_is_flagged(self):
        out = self.go(FUN + [{"id": "gp", "parent": REST, "proj": "A", "title": "[40] Book GP", "est": 15}])
        self.assertTrue(any("Book GP" in p for p in out["problems"]))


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
        fr = [FRIENDS, ongoing("Alex", 50), ongoing("Sam", 45)]
        self.assertEqual(self.names(self.go(fr), ("Alex", "Sam"))[0], "Alex")
        out = self.go(fr, [("Alex", "2026-11-22", "rest"), ("Sam", "2026-09-01", "work")])
        self.assertEqual(self.names(out, ("Alex", "Sam"))[0], "Sam")

    def test_recent_does_not_mean_ruled_out(self):
        out = self.go([FRIENDS, ongoing("Alex", 50)], [("Alex", "2026-11-23", "rest")])
        self.assertEqual(self.names(out, ("Alex",)), ["Alex"])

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
        self.assertTrue(self.names(self.go([FRIENDS, ongoing("Alex", 10)]), ("Alex",)))

    def test_share_is_weekly_not_daily(self):
        fr = [FRIENDS] + [ongoing(n, 40) for n in ("Alex", "Sam", "Riley")]
        ids = ("Alex", "Sam", "Riley")
        before = self.names(self.go(fr), ids)
        out = run(LOUD + fr, [("2026-11-30", 500, "A", "work", "task:Alex")])  # far more than the week's share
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
    def test_block_offers_the_top_n_in_order_and_needs_no_review(self):
        fr = [FRIENDS] + [ongoing(f"f{i}", 40 + i) for i in range(12)]
        out = run(LOUD + fr, [("2026-11-20", 5, "A", "work", "task:f11")])
        b = next(b for b in out["desired"] if b["summary"] == "Friends: pick one")
        lines = [l for l in b["description"].splitlines() if l.startswith("- ")]
        self.assertEqual(lines, [f"- f{i} (none logged)" for i in (10, 9, 8, 7, 6)][:DEFAULT_CONFIG["top_n"]])
        self.assertEqual(b["description"].splitlines()[-1], "pqm")
        self.assertFalse([u for u in out["unreviewed"] if u["id"].startswith("f")])

    def test_a_single_ongoing_task_is_just_itself(self):
        out = run(LOUD + [FRIENDS, ongoing("Alex", 40)])
        self.assertIn("Friends, such as: Alex", [b["summary"] for b in out["desired"]])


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
    T1 = {"id": "t1", "proj": "A", "title": "[60] Reply to the bank", "est": 30}
    T2 = {"id": "t2", "proj": "A", "title": "[55] Fix the old company's website", "est": 30}

    def test_unreviewed_tasks_block_the_whole_plan(self):
        out = run([self.T1, self.T2])
        self.assertEqual(out["status"], "needs_review")
        self.assertEqual({u["id"] for u in out["unreviewed"]}, {"t1", "t2"})
        self.assertEqual(out["create"] + out["update"] + out["delete"] + out["keep"], [])

    def test_rejected_task_is_never_booked(self):
        out = run([self.T1, self.T2], review=[("t1", "book", "no reply to the bank in sent mail"),
                                              ("t2", "not-mine", "formerly_mine: Example Co")])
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
