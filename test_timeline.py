"""Run: python3 -m unittest test_timeline"""
import unittest
from datetime import datetime

from timeline import draft

t = lambda hm: datetime.fromisoformat(f"2026-12-21T{hm}")
seen = lambda *ps: [{"at": f"2026-12-21T{a}", "address": b, "zone": c} for a, b, c in ps]
chat = lambda hm, folder="/ha", session="s": {"at": f"2026-12-21T{hm}", "tool": "codex", "folder": folder, "session": session}
KNOWN = [{"kind": "folder", "pattern": "ha", "name": "HA", "node_id": "task:ha", "project_id": "F"},
         {"kind": "address", "pattern": "Clinic St", "name": "Clinic", "node_id": "task:c", "project_id": "C"}]
TRIP = seen(("10:00", "1 My Rd", "not_home"), ("10:05", "Highway", "not_home"), ("10:10", "5 Clinic St", "not_home"),
            ("12:00", "Highway", "not_home"), ("12:05", "2 My Rd", "Otitori"))


def go(**kw):
    out = draft(t("08:00"), t("20:00"), known=KNOWN, **kw)
    assert out[0]["start"] == t("08:00") and out[-1]["end"] == t("20:00")
    assert all(a["end"] == b["start"] for a, b in zip(out, out[1:])), "gaps or overlaps"
    return [(f"{r['start']:%H:%M}", f"{r['end']:%H:%M}", r["what"], r["node_id"], r["certainty"]) for r in out]


class TimelineTest(unittest.TestCase):
    def test_no_evidence_is_unknown_all_day(self):
        self.assertEqual(go(), [("08:00", "20:00", "Unknown", None, "unknown")])

    def test_a_client_visit_with_its_driving(self):
        got = go(seen=TRIP, car=[{"at": "2026-12-21T10:00", "km": "9"}, {"at": "2026-12-21T12:00", "km": "9"}])
        self.assertEqual(got[1:4], [("10:00", "10:10", "Drove to Clinic", "task:c", "solid"), ("10:10", "12:00", "At Clinic", "task:c", "solid"),
                                    ("12:00", "12:05", "Drove to home", "task:c", "solid")])

    def test_going_out_without_the_car(self):
        self.assertIn("not in his car", go(seen=TRIP)[1][2])

    def test_an_unknown_place_says_where_and_no_more(self):
        got = go(seen=[{**p, "address": p["address"].replace("Clinic", "Mystery")} for p in TRIP])
        self.assertEqual(got[2][2:], ("At or near 5 Mystery St", None, "solid"))

    def test_chats_cover_the_place_and_unplaced_ones_take_it(self):
        got = go(seen=TRIP, chats=[chat("10:30"), chat("11:00", "/zzz")])
        self.assertEqual([r[3] for r in got if "10:10" <= r[0] < "12:00"], ["task:c", "task:ha", "task:c"])

    def test_short_pauses_join_and_long_ones_stay_unknown(self):
        got = go(chats=[chat("09:00"), chat("09:10"), chat("09:29"), chat("11:00")])
        self.assertEqual([(r[0], r[1]) for r in got if r[3]], [("09:00", "09:34"), ("11:00", "11:05")])

    def test_what_he_said_wins(self):
        got = go(chats=[chat("09:00"), chat("09:10")], told=[{"start": "2026-12-21T09:05", "end": "2026-12-21T10:00", "what": "Walked the dogs"}])
        self.assertEqual([(r[0], r[1], r[2]) for r in got[1:3]], [("09:00", "09:05", "HA"), ("09:05", "10:00", "Walked the dogs")])

    def test_the_later_correction_wins(self):
        say = lambda a, b, w: {"start": f"2026-12-21T{a}", "end": f"2026-12-21T{b}", "what": w, "counts_as": "rest"}
        got = go(told=[say("09:00", "11:00", "Reading"), say("10:00", "10:30", "Phone call")])
        self.assertEqual([r[2] for r in got], ["Unknown", "Reading", "Phone call", "Reading", "Unknown"])

    def test_two_agents_share_one_clock(self):
        got = go(chats=[chat("09:00"), chat("09:02", "/zzz", "b"), chat("09:04"), chat("09:06", "/zzz", "b")])
        self.assertEqual((got[1][0], got[-2][1]), ("09:00", "09:11"))


class DesktopEvents(unittest.TestCase):
    def test_one_message_is_not_five_minutes(self):
        rows = draft(t("09:00"), t("10:00"), activity=[chat("09:10"), chat("09:18")])
        self.assertEqual([r["certainty"] for r in rows], ["unknown"])

    def test_conversation_is_only_an_estimate_inside_a_gap(self):
        messages = [dict(chat(h, "signal/abc"), tool="signal") for h in ["09:10", "09:14"]]
        events = [dict(start="2026-12-21T09:12", end="2026-12-21T09:30", title="Call")]
        rows = draft(t("09:00"), t("10:00"), activity=messages, events=events)
        self.assertEqual((rows[1]["start"], rows[1]["end"], rows[1]["certainty"]),
                         (t("09:10"), t("09:12"), "likely"))
        self.assertEqual(rows[2]["what"], "Call")


if __name__ == "__main__":
    unittest.main()
