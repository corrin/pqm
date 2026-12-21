"""Run: python3 -m unittest test_ai_time"""
import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from ai_time import claude_code, codex, timesheet, topic

T0 = datetime(2026, 12, 20, 9, 0, tzinfo=timezone.utc)
at = lambda m: T0 + timedelta(minutes=m)
iso = lambda m: at(m).isoformat().replace("+00:00", "Z")


def log(rows):
    p = Path(tempfile.mkdtemp()) / "rollout-01a29218-9010-7990-9620-7ea686d12073.jsonl"
    p.write_text("\n".join(json.dumps(r) for r in rows) + '\n{"half')
    return p


class TimesheetTest(unittest.TestCase):
    def total(self, *ms):
        return [r["minutes"] for r in timesheet([(at(m), "codex", s, "f", f"{m}{s}") for m, s in ms], timezone.utc)]

    def test_short_gaps_count_and_long_ones_do_not(self):
        self.assertEqual(self.total((0, "a"), (10, "a"), (120, "a")), [10 + 5 + 5])

    def test_two_agents_at_once_share_the_clock(self):
        self.assertEqual(sum(self.total((0, "a"), (4, "b"), (8, "a"), (12, "b"))), 12 + 5)

    def test_a_resumed_session_is_not_counted_twice(self):
        m = (at(0), "codex", "a", "f", "hi")
        self.assertEqual(timesheet([m, m], timezone.utc)[0]["messages"], 1)

    def test_topic_drops_anything_secret_looking(self):
        t = topic("check the router key=abc eyJhbGciOiJSUzI1NiIsInR5cCI6IkpXVCJ9 a@b.co C:/x 021467784 please")
        self.assertEqual(t, "check the router please")


class ReaderTest(unittest.TestCase):
    def test_codex_counts_only_what_he_typed(self):
        said = lambda m, **k: {"timestamp": iso(m), "type": "event_msg", "payload": {"type": "item_completed", "item": {
            "type": "UserMessage", "content": [{"type": "text", "text": "hi"}], **k}}}
        meta = lambda src: {"type": "session_meta", "payload": {"cwd": "C:/ha", "source": src}}
        got = list(codex(log([meta("vscode"), said(0, client_id="x"), said(1)])))
        self.assertEqual([(g[0], g[2], g[3]) for g in got], [(at(0), "C:/ha", "hi")])
        self.assertEqual(list(codex(log([meta({"subagent": "guardian"}), said(0, client_id="x")]))), [])

    def test_claude_code_counts_only_what_he_typed(self):
        row = lambda m, c, **k: {"type": "user", "timestamp": iso(m), "cwd": "/w", "sessionId": "s", "message": {"content": c}, **k}
        got = list(claude_code(log([row(0, "hello"), row(1, [{"type": "tool_result"}]), row(2, "x", isSidechain=True),
                                    row(3, "x", isMeta=True), row(4, "<command-name>/clear"), row(5, [{"type": "text", "text": "yes"}])])))
        self.assertEqual([g[3] for g in got], ["hello", "yes"])


if __name__ == "__main__":
    unittest.main()
