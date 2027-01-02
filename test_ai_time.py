"""Run: python3 -m unittest test_ai_time"""
import json
import os
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from ai_time import claude_code, codex, collect, final_replies

T0 = datetime(2026, 12, 20, 9, 0, tzinfo=timezone.utc)
at = lambda m: T0 + timedelta(minutes=m)
iso = lambda m: at(m).isoformat().replace("+00:00", "Z")


def log(rows):
    p = Path(tempfile.mkdtemp()) / "rollout-00000000-0000-7000-8000-000000000001.jsonl"
    p.write_text("\n".join(json.dumps(r) for r in rows) + '\n{"half')
    return p


class ReaderTest(unittest.TestCase):
    def test_codex_outcome_requires_a_local_turn(self):
        def event(kind, **values):
            return dict(timestamp=iso(1), type="event_msg", payload=dict(type=kind, **values))
        request = event("item_completed", item=dict(type="UserMessage", client_id="local"))
        final = event("task_complete", turn_id="turn", last_agent_message="Done")
        meta = dict(type="session_meta", payload=dict(id="s", source="vscode"))
        rows = [meta, final, request, event("agent_message", message="intermediate"), final, final]
        self.assertEqual(list(final_replies(log(rows), "codex")), [(at(1),"s","turn","Done")])
        meta["payload"]["source"] = {"subagent": "review"}
        self.assertFalse(list(final_replies(log(rows), "codex")))

    def test_claude_outcome_excludes_tools_and_sidechains(self):
        def reply(reason, side=False):
            return dict(timestamp=iso(1), type="assistant", sessionId="s", uuid="u", isSidechain=side,
                        message=dict(stop_reason=reason, content=[dict(type="thinking", text="private"),
                                                                 dict(type="text", text="Ready")]))
        rows = [reply("tool_use"), reply("end_turn", True), reply("end_turn")]
        self.assertEqual(list(final_replies(log(rows), "claude-code")), [(at(1),"s","u","Ready")])

    def test_hook_clock_does_not_identify_a_turn(self):
        from source_context import recover
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            path = home / ".claude/projects/00000000-0000-7000-8000-000000000001.jsonl"
            path.parent.mkdir(parents=True)
            path.write_text(json.dumps(dict(type="user",timestamp=iso(1),message=dict(content="first"))))
            group = dict(tool="claude-code",computer="host",session=path.stem,folder="project",
                         events=[[at(1).timestamp(),5,"cli"]])
            self.assertEqual(list(recover([group],home,"host"))[0]["body"],"first")
            group["events"].append([at(1).timestamp()+0.1,5,"cli"])
            self.assertEqual(list(recover([group],home,"host")),[])

    def test_a_stale_modified_date_hides_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / ".claude/projects/p/s.jsonl"
            path.parent.mkdir(parents=True)
            def found(*extra):
                path.write_text("\n".join(json.dumps(r) for r in [
                    dict(type="user", timestamp=iso(1), message=dict(content="old")),
                    dict(type="user", timestamp=iso(60), message=dict(content="new")), *extra]))
                os.utime(path, (at(2).timestamp(),) * 2)
                return [row[4] for row in collect([Path(tmp)], at(30))]
            self.assertEqual(found(), ["new"])
            self.assertEqual(found(dict(type="attachment", timestamp=iso(61), data="x" * 1_100_000)), ["new"])
            self.assertEqual(list(collect([Path(tmp)], at(90)+timedelta(days=3650))), [])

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
