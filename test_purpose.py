import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from assign import portions
from purpose_report import render_purposes
from reconstruct import describe_events, reconstruct


class PurposeTest(unittest.TestCase):
    def test_unresolved_evidence(self):
        self.assertEqual(describe_events([]),"No events recorded")
        sample = dict(event="sample",app="foreground",application="Browser")
        call = dict(event="incoming call",app="phone",contact="A",answered=True,seconds=42)
        self.assertEqual(describe_events([sample,call,sample]),
                         "incoming call from A (42s) · 2 × Browser foreground sample")

    def test_visits_are_examples_without_minutes(self):
        visits = [dict(event="visit",app="chrome",id=["visit",i],page_id=["m","p",i],
                       at=f"2026-12-22T09:{i:02}:00Z",subject=str(i)) for i in (0,1,4,16)]
        facts = dict(events=visits,review_topics=[],reconciliation=dict(intervals=[]))
        first, second = reconstruct(facts,[],[])["timeline"]["highlights"]
        self.assertEqual((first["pages"],second["pages"]),(3,1))
        self.assertEqual([x["activity"] for x in first["examples"]],["0","4"])
        self.assertNotIn("minutes",first)

    def test_brushing_is_a_note_and_untimed_topics_stay_off_clock(self):
        event = dict(event="brushing",app="home",id=["brushing",6,1],
                     at="2026-12-22T09:04:44Z", end_at="2026-12-22T09:07:45Z", seconds=139)
        topic = dict(provider="claude",id=["review",1],source_id="a",topic="Research",
                     possible_done="Tested",possible_new="Check status")
        result = reconstruct(dict(events=[event],review_topics=[topic],
                                  reconciliation=dict(intervals=[])),[],[])
        self.assertEqual(result["timeline"]["clock"],[])
        note, = result["timeline"]["highlights"]
        self.assertEqual(note["end_at"],"2026-12-22T22:07:45")
        self.assertEqual(note["seconds"],139)
        self.assertEqual(len(result["timeline"]["untimed"]),1)
        self.assertEqual(result["possible_new"][0]["description"],"Check status")
        self.assertEqual(result["possible_done"][0]["description"],"Tested")

    def test_clip_and_leave_gaps(self):
        b = dict(start="2026-12-22T10:00", end="2026-12-22T10:45", kind="computer")
        p = dict(ref="purpose:plan", decision="single", sources=["codex"], evidence=[["codex","12","purpose:plan"]], start="2026-12-22T09:58", end="2026-12-22T10:09", session_id=12,
                 first_at="2026-12-22T09:58", purpose="Choose equipment", activity="Compare bikes",
                 allocation="Planning", outcome="Shortlist ready")
        clips = list(portions(b,[p]))
        self.assertEqual([((z-a).seconds//60, bool(item)) for a,z,item in clips],[(9,True),(36,False)])
        with TemporaryDirectory() as d:
            target = Path(d)/"purpose.html"
            topics = [dict(provider="claude",source_id=None,visits=0,topic="<exercise>")]
            rows = [{"start":b["start"],"minutes":9,"status":"classified"},
                    {"start":p["end"],"minutes":36,"status":"unknown"}]
            events = [dict(at="2026-12-21T21:09:00+00:00",app="chrome",event="visit",site="</script>"),
                      dict(at="2026-12-21T21:08:59+00:00",app="chrome",event="visit",site="before")]
            products = reconstruct(dict(events=events,review_topics=[],reconciliation=dict(intervals=[p])),rows,[b])
            self.assertEqual(products["timeline"]["clock"][1]["observed"],"</script>")
            self.assertEqual(render_purposes("2026-12-22",[b],[p],topics,rows,events,products,target),{"Planning":9})
            html = target.read_text(encoding="utf8")
            data, _ = json.JSONDecoder().raw_decode(html.split("const {periods,topics}=",1)[1])
            self.assertEqual([item["events"] for item in data["periods"]],
                             [[], [["10:08:59", events[1]]], [["10:09:00", events[0]]], []])
            self.assertEqual(html.count("</script>"),1)
            self.assertIn("&lt;/script&gt;",html)
            self.assertEqual(data["periods"][2]["observed"],"</script>")
            self.assertIn("&lt;exercise&gt;",html)
            self.assertIn("20.0%",html)
            self.assertIn("Unresolved",html)
