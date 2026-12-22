"""Run: python3 -m unittest test_clues"""
import json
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
        (d / f"{name}.json").write_text(json.dumps(rs))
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

    def test_the_car_reports_late_so_it_has_no_say(self):
        with_car = TRIP + at(("12:15", 2, AT[HOME]), ("12:30", 2, SHOP))
        self.assertEqual(clues(positions=with_car), clues(positions=TRIP))

    def test_a_new_place_has_coordinates_and_no_id(self):
        cs = clues(positions=at(("09:00", 1, ROAD), ("09:50", 1, AT[HOME])))
        self.assertEqual([(c["thing_id"], c["lat"]) for c in cs if c["kind"] == "stop"], [(None, ROAD[0])])

    def test_two_workspaces_share_one_clock(self):
        cs = clues(chats=[chat("09:00", REPO), chat("09:02", OTHER, 2), chat("09:04", REPO), chat("11:00", OTHER, 2)])
        self.assertEqual([(c["thing_id"], hm(c["start"]), hm(c["end"])) for c in cs],
                         [(REPO, "09:00", "09:02"), (OTHER, "09:02", "09:04"), (REPO, "09:04", "09:09"), (OTHER, "11:00", "11:05")])

    def test_a_cooker_runs_from_reading_to_reading(self):
        [c] = clues(readings=[reading(3, "17:30", 900), reading(3, "17:35", 5), reading(3, "17:40", 800), reading(3, "20:00", 3)])
        self.assertEqual((c["kind"], c["thing_id"], hm(c["start"]), hm(c["end"])), ("cooker on", HOB, "17:30", "17:50"))

    def test_any_sport_is_the_same_kind_of_clue(self):
        ex = [{"source": "strava", "source_id": str(n), "start": DAY + a, "end": DAY + b, "sport": s}
              for n, (a, b, s) in enumerate((("07:20", "08:00", "Swim"), ("10:30", "12:00", "Ride"), ("17:15", "18:00", "WeightTraining")))]
        self.assertEqual([(c["kind"], hm(c["start"]), c["sport"]) for c in clues(exercise=ex)],
                         [("exercise", "07:20", "Swim"), ("exercise", "10:30", "Ride"), ("exercise", "17:15", "WeightTraining")])
        with self.assertRaisesRegex(ValueError, "sport code"):
            clues(exercise=[{**ex[0], "sport": "went for a swim"}])

    def test_browsing_only_fills_what_no_chat_explains(self):
        visit = lambda t, site: {"id": t, "at": DAY + t, "site": site}
        cs = clues(chats=[chat("09:00", REPO), chat("09:10", REPO)], visits=[visit("09:05", "a.com"), visit("09:20", "a.com"), visit("09:25", "b.com")])
        self.assertEqual([(c["kind"], hm(c["start"]), hm(c["end"])) for c in cs],
                         [("chat", "09:00", "09:15"), ("browsing", "09:15", "09:25"), ("browsing", "09:25", "09:30")])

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

    def test_a_time_is_not_an_id(self):
        row = {"kind": "did", "source": "mail", "source_key": DAY + "T10:00", "at": DAY + "T10:00"}
        with self.assertRaises(ValueError):
            clues(done=[row])


if __name__ == "__main__":
    unittest.main()
