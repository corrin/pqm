"""Run: python3 -m unittest test_daysheet. Each test is something a real sheet got wrong."""
import unittest
from datetime import datetime, timedelta

from daysheet import SHORT, place, sheet

SUN, TUE = "2026-12-20", "2026-12-15"


def c(day, a, b, source, what, who="him", **extra):
    t = lambda x: datetime.fromisoformat(f"{day}T{x}")
    if "stops" in extra:
        extra["stops"] = [{"start": t(s), "end": t(e), "at": at} for s, e, at in extra["stops"]]
    return {"start": t(a), "end": t(b), "source": source, "who": who, "what": what, **extra}


chat = lambda day, a, b, folder="HA": c(day, a, b, "ai chat", folder)
heat = lambda day, a, b, what="hob": c(day, a, b, "house", what, "home")
work = c(TUE, "06:50", "17:10", "phone", "away from home", stops=[("07:26", "16:20", "385 Mt Wgtn Hwy")], km=38.5)


class SheetTest(unittest.TestCase):
    def go(self, day, cs, **kw):
        out = sheet(day, sorted(cs, key=lambda x: x["start"]), **kw)
        for a, b in zip(out, out[1:]):
            self.assertEqual(a["end"], b["start"], "gap or overlap")
        for b in out:
            self.assertTrue(b["end"] - b["start"] >= SHORT or b["sure"] == "told" or b["doing"].startswith("Out"), b)
        return [(f"{b['start']:%H:%M}", f"{b['end']:%H:%M}", b["doing"], b["sure"]) for b in out], out

    def test_flicking_between_folders_is_one_sitting(self):
        t0 = datetime.fromisoformat(f"{SUN}T19:00")
        cs = [{"start": t0 + timedelta(minutes=i), "end": t0 + timedelta(minutes=i + 1), "source": "ai chat", "who": "him", "what": "AB"[i % 3 == 0]} for i in range(90)]
        rows, out = self.go(SUN, cs + [c(SUN, "20:30", "20:30", "light", "bedroom light off")])
        self.assertEqual(len(rows), 1)
        self.assertEqual(out[0]["using"], {"A": 60, "B": 30})

    def test_a_day_off_starts_when_something_shows_him(self):
        self.assertEqual(self.go(SUN, [chat(SUN, "08:32", "10:00")])[0][0][0], "08:32")
        self.assertEqual(self.go(TUE, [chat(TUE, "08:32", "10:00")])[0][0][0], "05:50")
        self.assertEqual(self.go(TUE, [chat(TUE, "08:32", "10:00")], off=True)[0][0][0], "08:32")

    def test_cooking_that_began_before_he_got_home_was_someone_elses(self):
        rows, _ = self.go(TUE, [work, heat(TUE, "17:05", "17:25"), heat(TUE, "18:00", "18:45", "oven"), chat(TUE, "18:23", "18:48"), chat(TUE, "19:21", "21:33")])
        self.assertIn(("18:48", "19:21", "Dinner", "likely"), rows)
        self.assertIn(("17:10", "18:23", "At home", "unknown"), rows)

    def test_he_cooked_when_the_hob_went_on_in_his_own_gap(self):
        rows, _ = self.go(TUE, [work, heat(TUE, "18:15", "18:50"), chat(TUE, "20:00", "21:30")])
        self.assertIn(("18:15", "18:50", "Cooking dinner", "solid"), rows)
        self.assertIn(("18:50", "19:25", "Dinner", "likely"), rows)

    def test_dinner_when_the_oven_stays_on_into_the_evening(self):
        rows, _ = self.go(SUN, [chat(SUN, "13:00", "17:08"), heat(SUN, "17:30", "18:15"), heat(SUN, "17:30", "19:35", "oven"),
                                chat(SUN, "19:01", "22:00")])
        self.assertTrue(any(r[2] == "Cooking dinner" and r[0] == "17:30" and r[1] <= "19:01" for r in rows), rows)

    def test_the_dishwasher_going_on_means_dinner_is_over(self):
        rows, _ = self.go(SUN, [chat(SUN, "13:00", "17:08"), heat(SUN, "17:30", "18:15"), heat(SUN, "17:30", "19:35", "oven"),
                                c(SUN, "18:37", "18:37", "house", "dishwasher started", "home"), chat(SUN, "19:01", "22:00")])
        self.assertIn(("17:30", "18:15", "Cooking dinner", "solid"), rows)
        self.assertIn(("18:15", "19:01", "Dinner", "likely"), rows)

    def test_no_dinner_without_cooking(self):
        self.assertFalse([r for r in self.go(TUE, [work])[0] if "Dinner" in r[2]])

    def test_a_mail_is_a_line_not_a_block(self):
        rows, out = self.go(TUE, [work, c(TUE, "14:28", "14:28", "mail", "Told Kiwibank")])
        self.assertFalse([r for r in rows if "Kiwibank" in r[2]])
        self.assertTrue(any("Told Kiwibank" in x for b in out for x in b["clues"]))

    def test_a_workout_is_a_block(self):
        self.assertIn(("20:06", "20:51", "Weights", "likely"), self.go(TUE, [work, c(TUE, "20:06", "20:51", "strava", "Weights")])[0])

    def test_places_have_names(self):
        rows, _ = self.go(TUE, [work], places=[{"pattern": "385 Mt", "name": "the office"}])
        self.assertIn("Out: the office", [r[2] for r in rows])

    def test_next_door_to_the_office_on_a_saturday_is_the_office(self):
        sat = "2026-12-19"
        trip = c(sat, "13:13", "15:32", "phone", "away from home", km=47.8,
                 stops=[("13:44", "14:28", "393 Mount Wellington Hwy"), ("14:28", "15:01", "385 Mount Wellington Hwy")])
        rows, out = self.go(sat, [trip], places=[{"pattern": "385 Mount Wellington Hwy", "name": "the office"}])
        self.assertEqual(rows[0][2], "Out: the office")
        self.assertIn("the office 13:44-15:01", out[0]["clues"])

    def test_another_street_or_far_along_it_is_somewhere_else(self):
        known = [{"pattern": "385 Mount Wellington Hwy", "name": "the office"}]
        for a in ("20 Mount Wellington Hwy", "385 Great South Rd", "Mount Wellington Hwy"):
            self.assertEqual(place(a, known), a)

    def test_washing_at_home_is_no_part_of_a_day_at_work(self):
        out = self.go(TUE, [work, heat(TUE, "10:00", "11:00", "washing machine")])[1]
        self.assertFalse(any("washing" in x for b in out for x in b["clues"] if b["doing"].startswith("Out")))

    def test_what_he_said_beats_every_clue(self):
        rows, _ = self.go(SUN, [chat(SUN, "09:00", "11:00"), c(SUN, "09:30", "10:00", "he said", "Walked to the shop")])
        self.assertEqual([r[2] for r in rows][:3], ["At the computer: HA", "Walked to the shop", "At the computer: HA"])

    def test_blank_time_stays_unknown(self):
        rows, _ = self.go(SUN, [chat(SUN, "09:00", "10:00"), chat(SUN, "15:00", "16:00")])
        self.assertIn(("10:00", "15:00", "At home", "unknown"), rows)


if __name__ == "__main__":
    unittest.main()
