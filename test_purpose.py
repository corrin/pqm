import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from assign import portions
from purpose_report import render_purposes


class PurposeTest(unittest.TestCase):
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
            rows = [{"minutes":9,"status":"classified"},{"minutes":36,"status":"unknown"}]
            events = [dict(at="2026-12-21T21:09:00+00:00", site="</script>"),
                      dict(at="2026-12-21T21:08:59+00:00")]
            self.assertEqual(render_purposes("2026-12-22",[b],[p],topics,rows,events,target),{"Planning":9})
            html = target.read_text(encoding="utf8")
            data, _ = json.JSONDecoder().raw_decode(html.split("const {periods,topics}=",1)[1])
            self.assertEqual([item["events"] for item in data["periods"]],
                             [[], [["10:08:59", events[1]]], [["10:09:00", events[0]]], []])
            self.assertEqual(html.count("</script>"),1)
            self.assertIn("&lt;exercise&gt;",html)
            self.assertIn("20.0%",html)
            self.assertIn("Unresolved",html)
