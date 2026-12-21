"""Run: python3 -m unittest test_clues"""
import csv
import tempfile
import unittest
from pathlib import Path

from clues import collect

DAY = "2026-12-20T"


def clues(**files):
    d = Path(tempfile.mkdtemp())
    for name, rs in files.items():
        with open(d / f"{name}.csv", "w", newline="") as f:
            w = csv.DictWriter(f, rs[0].keys())
            w.writeheader()
            w.writerows(rs)
    return collect(d)


seen = lambda *ps: [{"at": DAY + a, "address": b, "zone": c} for a, b, c in ps]
steps = lambda *rs: [{"entity_id": "sensor.phone_steps", "at": DAY + a, "mean": "", "max": "", "change": n} for a, n in rs]
hm = lambda t: t.strftime("%H:%M")
TRIP = seen(("11:57", "1 My Rd", "not_home"), ("12:09", "85 Connaught St", "not_home"), ("12:57", "Godley Rd", "not_home"), ("13:03", "2 My Rd", "Otitori"))


class CluesTest(unittest.TestCase):
    def test_no_files_no_clues(self):
        self.assertEqual(collect(Path(tempfile.mkdtemp())), [])

    def test_a_trip_and_its_stop(self):
        [o] = clues(seen=TRIP)
        self.assertEqual((hm(o["start"]), hm(o["end"])), ("11:57", "13:03"))
        self.assertIn(("85 Connaught St", "12:09", "12:57"), [(s["at"], hm(s["start"]), hm(s["end"])) for s in o["stops"]])

    def test_a_car_that_reports_late_still_drove(self):
        [o] = clues(seen=TRIP, car=[{"at": DAY + "13:40", "km": "9.2"}])
        self.assertEqual(o["km"], 9.2)

    def test_the_phone_drifting_over_the_fence_is_not_a_trip(self):
        self.assertEqual(clues(seen=seen(("17:04", "80 My Rd", "not_home"), ("17:05", "1 My Rd", "home"))), [])

    def test_a_lump_of_steps_covers_the_time_since_the_last_one(self):
        [c] = clues(readings=steps(("10:00", 40), ("12:55", 1666)))
        self.assertEqual((hm(c["start"]), hm(c["end"]), c["steps"]), ("10:05", "13:00", 1666))

    def test_two_folders_share_one_clock(self):
        chat = lambda t, f: {"at": DAY + t, "tool": "codex", "folder": f, "session": "s"}
        cs = clues(chats=[chat("09:00", "C:\\x\\A"), chat("09:02", "/x/B"), chat("09:04", "C:\\x\\A"), chat("11:00", "/x/B")])
        self.assertEqual([(c["what"], hm(c["start"]), hm(c["end"])) for c in cs],
                         [("A", "09:00", "09:02"), ("B", "09:02", "09:04"), ("A", "09:04", "09:09"), ("B", "11:00", "11:05")])

    def test_appliances_are_anyones(self):
        hob = [{"entity_id": "sensor.x_ch15_power", "at": DAY + t, "mean": w, "max": w, "change": ""} for t, w in (("17:30", 900), ("17:35", 5), ("17:40", 800), ("20:00", 3))]
        [c] = clues(readings=hob)
        self.assertEqual((c["what"], c["who"], hm(c["start"]), hm(c["end"])), ("hob", "home", "17:30", "17:45"))


if __name__ == "__main__":
    unittest.main()
