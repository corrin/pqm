"""Run: python3 -m unittest test_job_brief"""
import json
import os
import unittest
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import job_brief

JOB = {"id": 1, "title": "Is the pump updated?", "remaining": "Needs version 4, not 9", "say": "Install version 4.", "tool": "claude-code",
       "chat": "abc", "computer": "desk", "folder": r"C:\My Home", "deadline": None}
REPLY = {"status": "jobs", "day": "2026-12-20", "jobs": [JOB], "unread": ["Codex: no saved reply at the end of \"Pump\"", "Codex: a cut reply", "parts of 2 chats hidden"],
         "open": 5, "before": 7, "waiting": 2}


class BriefTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.calls = []
        self.reply = REPLY

        def ask(*args, **kw):
            self.calls.append(args)
            return self.reply
        for p in (patch.object(job_brief, "DATA", Path(tmp.name)), patch.object(job_brief, "ask", ask),
                  patch.object(job_brief, "config", lambda: {"key": "k", "computer": "desk"}),
                  patch.object(job_brief, "nz_day", lambda: "2026-12-20"),
                  patch.dict(os.environ, {"CLAUDE_CODE_ENTRYPOINT": "cli"})):
            p.start()
            self.addCleanup(p.stop)

    def test_he_sees_the_job_once_a_day(self):
        out = json.loads(job_brief.brief({"source": "startup"}))
        self.assertEqual(out["systemMessage"],
                         'PQM: sorted? Answer like "1 yes".\n1. Is the pump updated?\nNot fully read: Codex')
        for part in (out["systemMessage"], "Left: Needs version 4, not 9", r'cd "C:\My Home"; claude --resume abc',
                     "Say there: Install version 4.", "5 unfinished in all (7 the day before): 3 for him, 2 waiting",
                     "parts of 2 chats hidden"):
            self.assertIn(part, out["hookSpecificOutput"]["additionalContext"])
        self.assertIsNone(job_brief.brief({"source": "startup"}))
        self.assertEqual(len(self.calls), 1)

    def test_only_his_own_new_sessions_count(self):
        self.assertIsNone(job_brief.brief({"source": "compact"}))
        for name in ("sdk-cli", "sdk-py"):
            with patch.dict(os.environ, {"CLAUDE_CODE_ENTRYPOINT": name}):
                self.assertIsNone(job_brief.brief({"source": "startup"}))
        self.assertEqual(self.calls, [])

    def test_before_the_run_it_asks_again_later(self):
        self.reply = {"status": "early"}
        self.assertIsNone(job_brief.brief({"source": "startup"}))
        self.reply = REPLY
        self.assertIsNotNone(job_brief.brief({"source": "resume"}))

    def test_a_missing_run_is_reported(self):
        self.reply = {"status": "missing", "day": "2026-12-20", "last": "2026-12-18T17:00:00Z"}
        self.assertIn("didn't run. It last ran 2026-12-18", json.loads(job_brief.brief({"source": "startup"}))["systemMessage"])

    def test_each_tool_reopens_its_own_way(self):
        self.assertEqual(job_brief.reopen({**JOB, "tool": "chatgpt"}, "desk"), "https://chatgpt.com/c/abc")
        self.assertEqual(job_brief.reopen({**JOB, "tool": "codex"}, "laptop"), r'on desk: cd "C:\My Home"; codex resume abc')


class DayTest(unittest.TestCase):
    def test_auckland_date(self):
        day = lambda hour, minute: job_brief.nz_day(datetime(2026, 12, 20, hour, minute, tzinfo=timezone.utc))
        self.assertEqual((day(10, 59), day(11, 0)), ("2026-12-20", "2026-12-21"))


if __name__ == "__main__":
    unittest.main()
