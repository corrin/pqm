"""Run: python3 -m unittest test_daysheet. Most of these are something a real sheet got wrong."""
import unittest
from datetime import datetime, timedelta

from daysheet import SHORT, Day, minutes_by_thing, written

SUN, TUE = "2026-12-20", "2026-12-15"
OFFICE, REPO, OTHER, HOB, OVEN = 10, 20, 21, 30, 31
THINGS = {i: {"name": f"thing {i}"} for i in (1, OFFICE, REPO, OTHER, HOB, OVEN)}
n = iter(range(1, 10**6))


def c(day, a, b, kind, thing=None, **extra):
    t = lambda x: datetime.fromisoformat(f"{day}T{x}")
    i = next(n)
    return {"id": i, "start": t(a), "end": t(b), "kind": kind, "thing_id": thing, "source": "test", "source_key": str(i), **extra}


chat = lambda day, a, b, thing=REPO: c(day, a, b, "chat", thing)
heat = lambda day, a, b, thing=HOB: c(day, a, b, "cooker on", thing)


def trip(day, a, b, *stops, on_foot=False):
    away = c(day, a, b, "away", 1, on_foot=on_foot)
    return [away] + [c(day, s, e, "stop", p, parent=away["source_key"], lat=-40.0, lon=175.0) for s, e, p in stops]


WORK = trip(TUE, "06:50", "17:10", ("07:26", "16:20", OFFICE))


class SheetTest(unittest.TestCase):
    def go(self, day, cs, off=False):
        cs = sorted(cs, key=lambda x: x["start"])
        bs, ends = Day(day, cs, off).sheet()
        for a, b in zip(bs, bs[1:]):
            self.assertEqual(a["end"], b["start"], "gap or overlap")
        ids = {x["id"] for x in cs}
        for b in bs:
            self.assertTrue(b["end"] - b["start"] >= SHORT or b["kind"] in ("told", "away", "exercise"), b)
            self.assertFalse({"sure", "maybe"} & set(b), "a block is one answer")
            self.assertLessEqual(set(b["evidence"]), ids)
        for b in written(day, bs, ends, [], cs, THINGS)["blocks"]:
            for why in b["because"]:
                self.assertTrue(why["source"] and why["source_key"], "a reason with no raw row behind it")
        return [(f"{b['start']:%H:%M}", f"{b['end']:%H:%M}", b["kind"]) for b in bs], bs

    def test_flicking_between_workspaces_is_one_sitting(self):
        t0 = datetime.fromisoformat(f"{SUN}T19:00")
        cs = [chat(SUN, f"{t0 + timedelta(minutes=i):%H:%M}", f"{t0 + timedelta(minutes=i + 1):%H:%M}", OTHER if i % 3 == 0 else REPO) for i in range(90)]
        rows, bs = self.go(SUN, cs + [c(SUN, "20:30", "20:30", "light off")])
        self.assertEqual(len(rows), 1)
        got = minutes_by_thing(bs[0], {x["id"]: x for x in cs})
        self.assertEqual({k: round(v) for k, v in got.items()}, {REPO: 60, OTHER: 30})

    def test_a_day_off_starts_when_something_shows_him(self):
        self.assertEqual(self.go(SUN, [chat(SUN, "08:32", "10:00")])[0][0][0], "08:32")
        self.assertEqual(self.go(TUE, [chat(TUE, "08:32", "10:00")])[0][0][0], "05:50")
        self.assertEqual(self.go(TUE, [chat(TUE, "08:32", "10:00")], off=True)[0][0][0], "08:32")

    def test_the_place_is_where_he_was_longest_whatever_the_day(self):
        cs = trip(SUN, "13:13", "15:32", ("13:20", "13:40", None), ("13:44", "14:28", OFFICE), ("14:28", "15:01", OFFICE))
        self.assertEqual(self.go(SUN, cs)[1][0]["place_id"], OFFICE)

    def test_cooking_that_began_before_he_got_home_was_someone_elses(self):
        rows, _ = self.go(TUE, WORK + [heat(TUE, "17:05", "17:25"), heat(TUE, "18:00", "18:45", OVEN), chat(TUE, "18:23", "18:48"), chat(TUE, "19:21", "21:33")])
        self.assertIn(("18:48", "19:21", "dinner"), rows)
        self.assertIn(("17:10", "18:23", "at home"), rows)

    def test_dinner_starts_when_the_hob_does(self):
        rows, _ = self.go(TUE, WORK + [heat(TUE, "18:15", "18:50"), chat(TUE, "20:00", "21:30")])
        self.assertIn(("18:15", "19:25", "dinner"), rows)

    def test_dinner_when_the_oven_stays_on_into_the_evening(self):
        rows, _ = self.go(SUN, [chat(SUN, "13:00", "17:08"), heat(SUN, "17:30", "18:15"), heat(SUN, "17:30", "19:35", OVEN), chat(SUN, "19:01", "22:00")])
        self.assertIn(("17:30", "19:01", "dinner"), rows)

    def test_browsing_while_it_cooks_is_still_dinner(self):
        rows, _ = self.go(TUE, WORK + [heat(TUE, "17:50", "19:40"), c(TUE, "18:20", "18:45", "browsing", site="a.com")])
        self.assertIn(("17:50", "20:15", "dinner"), rows)

    def test_no_dinner_without_cooking(self):
        self.assertNotIn("dinner", [r[2] for r in self.go(TUE, WORK)[0]])

    def test_a_mail_is_evidence_not_a_block(self):
        mail = c(TUE, "14:28", "14:28", "did")
        rows, bs = self.go(TUE, WORK + [mail])
        self.assertEqual([b["kind"] for b in bs if mail["id"] in b["evidence"]], ["away"])

    def test_exercise_is_a_block_whatever_the_sport(self):
        for sport in ("Swim", "WeightTraining"):
            self.assertIn(("20:06", "20:51", "exercise"), self.go(TUE, WORK + [c(TUE, "20:06", "20:51", "exercise", sport=sport)])[0])

    def test_out_on_foot_to_nowhere_in_particular_is_a_walk(self):
        _, bs = self.go(TUE, WORK + trip(TUE, "19:39", "20:03", ("19:45", "20:00", None), on_foot=True))
        self.assertIn(("exercise", "Walk"), [(b["kind"], b["sport"]) for b in bs])

    def test_a_ride_is_the_block_not_somewhere_he_was(self):
        ride = c(SUN, "10:05", "11:30", "exercise", sport="Ride")
        _, bs = self.go(SUN, trip(SUN, "10:00", "11:40", ("10:10", "11:00", None)) + [ride])
        self.assertEqual((bs[0]["kind"], bs[0]["sport"]), ("exercise", "Ride"))
        self.assertIn(ride["id"], bs[0]["evidence"])

    def test_what_he_said_beats_every_clue(self):
        said = c(SUN, "09:30", "10:00", "told", todoist_id="x", time_kind="work")
        self.assertEqual([r[2] for r in self.go(SUN, [chat(SUN, "09:00", "11:00"), said])[0]][:3], ["computer", "told", "computer"])

    def test_doubt_is_a_question_and_never_in_the_sheet(self):
        cs = [chat(SUN, "09:00", "10:00"), chat(SUN, "10:40", "11:00"), chat(SUN, "15:00", "16:00")] + trip(SUN, "16:10", "17:30", ("16:20", "17:20", None))
        day = Day(SUN, sorted(cs, key=lambda x: x["start"]))
        qs = day.questions(day.sheet()[0])
        self.assertEqual([(q["kind"], f"{q['start']:%H:%M}") for q in qs], [("doing", "17:30"), ("doing", "11:00"), ("place", "16:20")])

    def test_blank_time_is_time_at_home(self):
        self.assertIn(("10:00", "15:00", "at home"), self.go(SUN, [chat(SUN, "09:00", "10:00"), chat(SUN, "15:00", "16:00")])[0])


if __name__ == "__main__":
    unittest.main()
