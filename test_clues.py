"""Run: python3 -m unittest test_clues"""
import csv
import tempfile
import unittest
from pathlib import Path

from clues import collect

DAY = "2026-12-20T"
ME, PHONE, CAR, HOME, PARK, HOB, LIGHT, REPO, OTHER = range(1, 10)
# made-up coordinates; .001 of latitude is 111 metres
AT = {HOME: (-40.0, 175.0), PARK: (-40.05, 175.03)}
ROAD, SHOP = (-40.02, 175.01), (-40.026, 175.01)
KINDS = {ME: "person", PHONE: "phone", CAR: "vehicle", HOME: "place", PARK: "place", HOB: "cooker", LIGHT: "bedroom light", REPO: "workspace", OTHER: "workspace"}
BASE = {
    "things": [{"id": i, "kind": k, "name": f"thing {i}"} for i, k in KINDS.items()],
    "roles": [{"role": "me", "thing_id": ME}, {"role": "home", "thing_id": HOME}],
    "place_areas": [{"thing_id": i, "lat": la, "lon": lo, "radius": m} for (i, (la, lo)), m in zip(AT.items(), (150, 400))],
    "sensors": [{"id": n, "metric_id": m, "thing_id": t, "working_above": w} for n, m, t, w in
                ((1, "position", PHONE, ""), (2, "position", CAR, ""), (3, "watts", HOB, 100), (4, "light", LIGHT, ""))]}
hm = lambda t: t.strftime("%H:%M")


def clues(**files):
    d = Path(tempfile.mkdtemp())
    for name, rs in {**BASE, **files}.items():
        with open(d / f"{name}.csv", "w", newline="") as f:
            w = csv.DictWriter(f, rs[0].keys())
            w.writeheader()
            w.writerows(rs)
    return collect(d)[0]


def at(*ps, accuracy=20):
    return [{"sensor_id": s, "at": DAY + t, "lat": la, "lon": lo, "accuracy": accuracy} for t, s, (la, lo) in ps]


def stops(cs):
    return [(c["thing_id"], hm(c["start"]), hm(c["end"])) for c in cs if c["kind"] == "stop"]


TRIP = at(("11:00", 1, AT[HOME]), ("11:57", 1, ROAD), ("12:09", 1, AT[PARK]), ("12:57", 1, ROAD), ("13:03", 1, AT[HOME]))
reading = lambda sensor, t, value="", state="": {"sensor_id": sensor, "at": DAY + t, "value": value, "state": state}
chat = lambda t, thing, session=1: {"session_id": session, "at": DAY + t, "thing_id": thing}


class CluesTest(unittest.TestCase):
    def test_nothing_in_nothing_out(self):
        self.assertEqual(clues(), [])

    def test_a_trip_and_its_stop(self):
        cs = clues(positions=TRIP)
        away = [c for c in cs if c["kind"] == "away"]
        self.assertEqual([(hm(c["start"]), hm(c["end"]), c["thing_id"]) for c in away], [("11:57", "13:03", ME)])
        self.assertIn((PARK, "12:09", "12:57"), stops(cs))
        self.assertTrue(all(c["parent"] == away[0]["source_key"] for c in cs if c["kind"] == "stop"))

    def test_pace_tells_a_walk_from_a_drive(self):
        foot = lambda *ps: [c["on_foot"] for c in clues(positions=at(*ps)) if c["kind"] == "away"]
        near = (-40.007, 175.0)                                   # 780 m
        self.assertEqual(foot(("19:30", 1, AT[HOME]), ("19:45", 1, near), ("20:03", 1, AT[HOME])), [True])
        self.assertEqual(foot(("11:50", 1, AT[HOME]), ("11:57", 1, ROAD), ("12:09", 1, AT[PARK]), ("13:03", 1, AT[HOME])), [False])

    def test_a_wobble_or_a_vague_position_is_not_a_trip(self):
        wobble = at(("17:04", 1, (-40.001, 175.0)), ("17:09", 1, AT[HOME]))
        self.assertEqual(clues(positions=wobble + at(("18:00", 1, ROAD), ("18:20", 1, AT[HOME]), accuracy=900)), [])

    def test_walking_round_the_park_stays_at_the_park(self):
        cs = clues(positions=at(("11:57", 1, ROAD), ("12:09", 1, AT[PARK]), ("12:20", 1, (-40.0475, 175.03)), ("12:35", 1, (-40.0525, 175.03)),
                                ("12:57", 1, ROAD), ("13:03", 1, AT[HOME])))
        self.assertEqual({s[0] for s in stops(cs)[1:]}, {PARK})

    def test_the_parked_car_settles_where_the_phone_was_last_heard(self):
        cs = clues(positions=at(("09:00", 1, ROAD), ("09:03", 2, SHOP), ("09:40", 1, ROAD), ("09:50", 1, AT[HOME])))
        self.assertIn(SHOP, [(c["lat"], c["lon"]) for c in cs if c["kind"] == "stop"])

    def test_someone_else_driving_the_car_says_nothing_about_him(self):
        self.assertEqual(clues(positions=at(("09:00", 1, AT[HOME]), ("09:10", 2, (-40.3, 175.3)), ("10:00", 2, (-40.3, 175.3)))), [])

    def test_a_new_place_has_coordinates_and_no_id(self):
        cs = clues(positions=at(("09:00", 1, ROAD), ("09:50", 1, AT[HOME])))
        self.assertEqual([(c["thing_id"], c["lat"]) for c in cs if c["kind"] == "stop"], [(None, ROAD[0])])

    def test_two_workspaces_share_one_clock(self):
        cs = clues(chats=[chat("09:00", REPO), chat("09:02", OTHER, 2), chat("09:04", REPO), chat("11:00", OTHER, 2)])
        self.assertEqual([(c["thing_id"], hm(c["start"]), hm(c["end"])) for c in cs],
                         [(REPO, "09:00", "09:02"), (OTHER, "09:02", "09:04"), (REPO, "09:04", "09:09"), (OTHER, "11:00", "11:05")])

    def test_a_cooker_runs_from_reading_to_reading(self):
        [c] = clues(readings=[reading(3, "17:30", 900), reading(3, "17:35", 5), reading(3, "17:40", 800), reading(3, "20:00", 3)])
        self.assertEqual((c["kind"], c["thing_id"], hm(c["start"]), hm(c["end"])), ("cooker on", HOB, "17:30", "17:45"))

    def test_any_sport_is_the_same_kind_of_clue(self):
        done = [{"kind": "exercise", "source": "strava", "source_key": str(n), "at": DAY + t, "minutes": m, "thing_id": "", "label": x}
                for n, (t, m, x) in enumerate((("08:00", 40, "swim"), ("12:00", 90, "bike ride"), ("18:00", 45, "gym")))]
        self.assertEqual([(c["kind"], hm(c["start"]), c["label"]) for c in clues(done=done)],
                         [("exercise", "07:20", "swim"), ("exercise", "10:30", "bike ride"), ("exercise", "17:15", "gym")])

    def test_an_unregistered_sensor_stops_the_run(self):
        with self.assertRaisesRegex(ValueError, "99"):
            clues(readings=[reading(99, "09:00", 5)])

    def test_an_unknown_workspace_stops_the_run(self):
        with self.assertRaisesRegex(ValueError, "77"):
            clues(chats=[chat("09:00", 77)])

    def test_names_change_nothing(self):
        other = [{**t, "name": "x"} for t in BASE["things"]]
        files = dict(positions=TRIP, chats=[chat("09:00", REPO)], readings=[reading(3, "17:30", 900), reading(4, "06:00", state="on")])
        self.assertEqual(clues(**files), clues(**files, things=other))

    def test_every_clue_points_at_one_raw_row(self):
        cs = clues(positions=TRIP, readings=[reading(3, "17:30", 900), reading(4, "06:00", state="on")])
        self.assertEqual(len({(c["kind"], c["source"], c["source_key"]) for c in cs}), len(cs))
        self.assertEqual([c["id"] for c in cs], list(range(1, len(cs) + 1)))


if __name__ == "__main__":
    unittest.main()
