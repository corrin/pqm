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


steps = lambda *rs: [{"entity_id": "sensor.phone_steps", "at": DAY + a, "mean": "", "max": "", "change": n} for a, n in rs]
hm = lambda t: t.strftime("%H:%M")
# made-up coordinates; .001 of latitude is 111 metres
HOME, PARK, ROAD = (-40.0, 175.0), (-40.05, 175.03), (-40.02, 175.01)
PLACES = [{"name": n, "lat": la, "lon": lo, "radius": m} for n, (la, lo), m in (("home", HOME, 150), ("the park", PARK, 400))]


def at(*ps, accuracy=20):
    return [{"at": DAY + t, "source": who, "lat": la, "lon": lo, "accuracy": accuracy} for t, who, (la, lo) in ps]


TRIP = at(("11:00", "phone", HOME), ("11:57", "phone", ROAD), ("12:09", "phone", PARK), ("12:57", "phone", ROAD), ("13:03", "phone", HOME))


class CluesTest(unittest.TestCase):
    def test_no_files_no_clues(self):
        self.assertEqual(collect(Path(tempfile.mkdtemp())), [])

    def test_a_trip_and_its_stop(self):
        [o] = clues(positions=TRIP, places=PLACES)
        self.assertEqual((hm(o["start"]), hm(o["end"])), ("11:57", "13:03"))
        self.assertIn(("the park", "12:09", "12:57"), [(s["at"], hm(s["start"]), hm(s["end"])) for s in o["stops"]])

    def test_a_car_that_reports_late_still_drove(self):
        [o] = clues(positions=TRIP, places=PLACES, car=[{"at": DAY + "13:40", "km": "9.2"}])
        self.assertEqual(o["km"], 9.2)

    def test_a_wobble_or_a_vague_reading_at_home_is_not_a_trip(self):
        wobble = at(("17:04", "phone", (-40.001, 175.0)), ("17:09", "phone", HOME))
        vague = at(("18:00", "phone", ROAD), ("18:20", "phone", HOME), accuracy=900)
        self.assertEqual(clues(positions=wobble + vague, places=PLACES), [])

    def test_walking_round_the_park_stays_at_the_park(self):
        round_it = at(("11:57", "phone", ROAD), ("12:09", "phone", PARK), ("12:20", "phone", (-40.0475, 175.03)),
                      ("12:35", "phone", (-40.0525, 175.03)), ("12:57", "phone", ROAD), ("13:03", "phone", HOME))
        [o] = clues(positions=round_it, places=PLACES)
        self.assertEqual({s["at"] for s in o["stops"][1:]}, {"the park"})

    def test_the_parked_car_settles_where_the_phone_was_last_heard(self):
        # the phone's last word was on the road; the car says where they stopped, 700 m on
        shop = (-40.026, 175.01)
        [o] = clues(positions=at(("09:00", "phone", ROAD), ("09:03", "car", shop), ("09:40", "phone", ROAD), ("09:50", "phone", HOME)), places=PLACES)
        self.assertIn(shop, [(s["lat"], s["lon"]) for s in o["stops"]])

    def test_someone_else_driving_the_car_says_nothing_about_him(self):
        far = (-40.3, 175.3)
        cs = clues(positions=at(("09:00", "phone", HOME), ("09:10", "car", far), ("10:00", "car", far)), places=PLACES)
        self.assertEqual(cs, [])

    def test_a_new_place_keeps_its_coordinates_and_nearest_address(self):
        [o] = clues(positions=at(("09:00", "phone", ROAD), ("09:50", "phone", HOME)), places=PLACES, seen=[{"at": DAY + "09:00", "address": "7 New Rd\nTown"}])
        self.assertEqual([(s["at"], s["near"], s["lat"]) for s in o["stops"]], [(None, "7 New Rd", ROAD[0])])

    def test_home_must_be_known(self):
        with self.assertRaises(ValueError):
            clues(positions=TRIP)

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
