"""Run: python3 -m unittest test_ai_time"""
import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from ai_time import claude_code, codex

T0 = datetime(2026, 12, 20, 9, 0, tzinfo=timezone.utc)
at = lambda m: T0 + timedelta(minutes=m)
iso = lambda m: at(m).isoformat().replace("+00:00", "Z")


def log(rows):
    p = Path(tempfile.mkdtemp()) / "rollout-01a29218-9010-7990-9620-7ea686d12073.jsonl"
    p.write_text("\n".join(json.dumps(r) for r in rows) + '\n{"half')
    return p


class ReaderTest(unittest.TestCase):
    def test_hook_clock_does_not_identify_a_turn(self):
        from source_context import prompts
        from hashlib import sha256
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            path = home / ".claude/projects/01a29218-9010-7990-9620-7ea686d12073.jsonl"
            path.parent.mkdir(parents=True)
            path.write_text(json.dumps(dict(type="user",timestamp=iso(1),message=dict(content="first"))))
            index = home/"turn-index.jsonl"
            index.write_text(json.dumps(["claude-code",path.stem,iso(0),sha256(b"first").hexdigest()]))
            def event(t):
                return dict(event="prompt",computer="host",app="claude-code",origin="cli",at=iso(t),
                            conversation_id=["claude-code","host",path.stem])
            self.assertEqual(list(prompts([event(0),event(1)],home,"host",index)),[(event(0),"first")])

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
