"""Run: python3 -m unittest test_chatlog. With CHATLOG_TEST_DB set to a throwaway Postgres that has chatlog.sql
loaded, the fake Neon passes each call on to it."""
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

ME = Path(__file__).with_name("chatlog.py")
KEY = "postgresql://chat_writer:pw@ep-x.example.neon.tech/neondb"


class FakeNeon(BaseHTTPRequestHandler):
    calls, down, save_text = [], False, False

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if FakeNeon.down or self.headers["Neon-Connection-String"] != KEY:
            self.send_response(500); self.end_headers(); self.wfile.write(b"down"); return
        if "job_brief" in body["query"]:
            self.send_response(200); self.end_headers(); self.wfile.write(b'{"rows": [{"r": true}]}'); return
        computer, rows = body["params"][0], json.loads(body["params"][1])
        procedure = "record_outcomes" if "ai_chats.record_outcomes(" in body["query"] else "record"
        FakeNeon.calls.append((computer, rows, procedure))
        db = os.environ.get("CHATLOG_TEST_DB")
        if db:
            out = subprocess.run(["psql", db, "-qAt", "-v", "ON_ERROR_STOP=1", "-v", f"c={computer}", "-v", f"r={json.dumps(rows)}"],
                                 input=f"set role chat_writer; select ai_chats.{procedure}(:'c', :'r'::jsonb);", capture_output=True, text=True, check=True).stdout
            r = json.loads(out)
        else:
            r = {"added": len(rows), "save_text": FakeNeon.save_text}
        self.send_response(200); self.end_headers(); self.wfile.write(json.dumps({"rows": [{"r": r}]}).encode())

    def log_message(self, *a):
        pass


def chatlog_rows(env, rows):
    code = "import json, sys, chatlog; print(chatlog.send(json.load(sys.stdin)))"
    return int(subprocess.run([sys.executable, "-c", code], input=json.dumps(rows), text=True, capture_output=True,
                              env=env, cwd=ME.parent, check=True).stdout)


class ChatlogTest(unittest.TestCase):
    def setUp(self):
        FakeNeon.calls, FakeNeon.down, FakeNeon.save_text = [], False, False
        self.server = HTTPServer(("127.0.0.1", 0), FakeNeon)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        (self.home / ".claude").mkdir(); (self.home / ".codex").mkdir()
        keep = {k: v for k, v in os.environ.items() if not k.startswith("CLAUDE") and k != "CODEX_HOME"}
        self.data = self.home / ".chatlog-data"
        self.env = {**keep, "HOME": str(self.home), "USERPROFILE": str(self.home),
                    "CHATLOG_DATA": str(self.data), "CHATLOG_KEY": KEY,
                    "CHATLOG_URL": f"http://127.0.0.1:{self.server.server_port}/sql", "NO_PROXY": "127.0.0.1"}

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()

    def run_(self, *args, event=None, **env):
        command = [sys.executable, str(ME)]
        if args[0] == "hook":
            # Each hook competes for the real filesystem lock. Record launches without detaching a worker.
            command = [sys.executable, "-c", """
import chatlog
def record(args, **kwargs):
    with (chatlog.DATA / "launches").open("a") as log:
        print(args[-1], file=log)
chatlog.subprocess.Popen = record
chatlog.main()
"""]
        return subprocess.run([*command, *args], input=json.dumps(event) if event else "", text=True,
                              capture_output=True, env={**self.env, **env}, cwd=ME.parent, timeout=60)

    def say(self, text="hello", tool="codex", session="s1", **kw):
        env = kw.pop("env", {})
        r = self.run_("hook", tool, event={"session_id": session, "cwd": "/w", "prompt": text, **kw}, **env)
        self.assertEqual((r.returncode, r.stdout, r.stderr), (0, "", ""))

    def spool(self):
        return [json.loads(l) for l in (self.data / "spool.jsonl").read_text().splitlines()]

    def test_install_keeps_existing_hooks_and_can_run_twice(self):
        theirs = {"model": "x", "hooks": {"UserPromptSubmit": [{"hooks": [{"type": "command", "command": "mine"}]}]}}
        f = self.home / ".claude/settings.json"
        f.write_text(json.dumps(theirs))
        for _ in range(2):
            r = self.run_("install")
            self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        got = json.loads(f.read_text())
        self.assertEqual((got["model"], len(got["hooks"]["UserPromptSubmit"])), ("x", 2))
        self.assertEqual(len(json.loads((self.home / ".codex/hooks.json").read_text())["hooks"]["UserPromptSubmit"]), 1)
        if os.name == "posix":
            self.assertEqual(os.stat(self.data / "config.json").st_mode & 0o77, 0)
        self.run_("uninstall")
        self.assertEqual(json.loads(f.read_text()), theirs)

    def test_a_wrong_key_changes_nothing(self):
        self.assertNotEqual(self.run_("install", CHATLOG_KEY=KEY + "x").returncode, 0)
        self.assertFalse((self.home / ".codex/hooks.json").exists())

    def test_stop_is_opt_in_and_separate_from_prompts(self):
        self.run_("install")
        self.say(hook_event_name="Stop", last_assistant_message="ignored")
        self.assertFalse((self.data / "spool.jsonl").exists())
        for _ in range(2):
            self.assertEqual(self.run_("enable-outcomes").returncode, 0)
        files = [self.home/".codex/hooks.json", self.home/".claude/settings.json"]
        for path in files:
            self.assertEqual(len(json.loads(path.read_text())["hooks"]["Stop"]), 1)
        FakeNeon.calls.clear()
        self.say("Can you check?")
        self.say(hook_event_name="Stop", last_assistant_message="Tests passed", turn_id="turn1")
        self.say(tool="claude-code", hook_event_name="Stop", last_assistant_message="password: private")
        self.say(hook_event_name="Stop", last_assistant_message=None)
        self.say(hook_event_name="Stop", agent_id="child", last_assistant_message="child result")
        self.assertNotIn("private", str(self.spool()))
        self.assertEqual(self.run_("status").returncode, 0)
        prompts, replies = FakeNeon.calls
        self.assertEqual((prompts[2], len(prompts[1])), ("record", 1))
        self.assertEqual(replies[2], "record_outcomes")
        first, second = replies[1]
        self.assertEqual((first["answer_id"], first["body"]), ("turn1", "Tests passed"))
        self.assertEqual(second["withheld"], "possible_credential")
        self.assertNotIn("body", second)
        self.run_("disable-outcomes")
        for path in files:
            self.assertEqual(list(json.loads(path.read_text())["hooks"]), ["UserPromptSubmit"])

    def test_brief_is_opt_in_and_for_claude_code_only(self):
        self.run_("install")
        for _ in range(2):
            self.assertEqual(self.run_("enable-brief").returncode, 0)
        hooks = lambda p: json.loads((self.home / p).read_text())["hooks"]
        self.assertEqual(len(hooks(".claude/settings.json")["SessionStart"]), 1)
        self.assertNotIn("SessionStart", hooks(".codex/hooks.json"))
        self.run_("disable-brief")
        self.assertEqual(list(hooks(".claude/settings.json")), ["UserPromptSubmit"])

    def test_reply_filter_retains_results_and_omits_key_blocks(self):
        from source_text import reply_wording
        reply = "Success\npassword: sensitive\n-----BEGIN RSA PRIVATE KEY-----\nprivate\n-----END RSA PRIVATE KEY-----\nTested"
        body = reply_wording(reply)["body"]
        self.assertEqual(body, "Success\n[possible credential omitted]\n[possible credential omitted]\nTested")
        self.assertEqual(reply_wording("password: hidden"), {"withheld":"possible_credential"})
        long = reply_wording("Start\n" + "word " * 7000 + "\nFinish")["body"]
        self.assertLessEqual(len(long), 32000)
        self.assertTrue(long.startswith("Start") and long.endswith("Finish"))

    def test_metadata_only_prompt_setting(self):
        self.run_("install")
        path = self.data/"config.json"
        path.write_text(json.dumps(dict(json.loads(path.read_text()), prompt_text=False)))
        self.say("not uploaded")
        self.assertNotIn("body", self.spool()[0])

    def test_backfill_respects_activation_and_does_not_print_replies(self):
        from datetime import datetime, timedelta
        self.run_("install")
        self.assertNotEqual(self.run_("backfill-outcomes").returncode, 0)
        self.run_("enable-outcomes")
        cutoff = datetime.fromisoformat(json.loads((self.data/"config.json").read_text())["outcomes_since"])
        folder = self.home/".claude/projects"
        folder.mkdir()
        rows = [dict(timestamp=(cutoff-timedelta(days=d)).isoformat(), type="assistant", uuid=str(d),
                     sessionId="trial", message=dict(stop_reason="end_turn",
                     content=[dict(type="text", text="password: confidential" if d==1 else "private reply")]))
                for d in (0,1,14,15)]
        (folder/"trial.jsonl").write_text("\n".join(map(json.dumps,rows)))
        FakeNeon.calls.clear()
        preview = self.run_("preview-outcomes")
        self.assertEqual(preview.returncode, 0)
        self.assertNotIn("private reply", preview.stdout)
        self.assertFalse(FakeNeon.calls)
        for _ in range(2):
            self.assertEqual(self.run_("backfill-outcomes").returncode, 0)
        self.assertEqual(FakeNeon.calls[0], FakeNeon.calls[1])
        self.assertEqual([r["answer_id"] for r in FakeNeon.calls[0][1]], ["1","14"])
        self.assertNotIn("confidential", str(FakeNeon.calls))

    def test_messages_wait_then_go_together(self):
        self.run_("install"); FakeNeon.calls.clear()
        t = time.time()
        for i in range(5):
            self.say(f"m{i}")
        self.assertLess(time.time() - t, 5)
        self.assertEqual(FakeNeon.calls, [])
        self.assertIn("5 added", self.run_("status").stdout)
        self.assertEqual(len(FakeNeon.calls), 1)

    def test_only_one_sender_waits(self):
        self.run_("install")
        for i in range(4):
            self.say(f"m{i}")
        self.assertEqual((self.data / "launches").read_text().splitlines(), ["send-later"])

    def test_catch_up_sends_what_the_hook_missed(self):
        self.run_("install"); FakeNeon.calls.clear()
        config = json.loads((self.data / "config.json").read_text())
        config["installed"] = "2026-12-20T00:00:00+00:00"
        (self.data / "config.json").write_text(json.dumps(config))
        now = datetime.now(timezone.utc)
        def typed(minutes, text):
            return dict(type="user", sessionId="s1", cwd="/w", message=dict(content=text),
                        timestamp=(now - timedelta(minutes=minutes)).isoformat())
        log = self.home / ".claude/projects/p/s1.jsonl"
        log.parent.mkdir(parents=True)
        log.write_text("\n".join(json.dumps(r) for r in [typed(4320, "old"), typed(60, "missed"), typed(1, "waiting"),
                                                         typed(59, "[Request interrupted by user]")]))
        self.assertIn("1 missed", self.run_("catch-up").stdout)
        self.assertEqual([(r["body"], r["origin"]) for _, rows, _ in FakeNeon.calls for r in rows], [("missed", "log")])
        self.assertIn("1 messages the hooks missed", (self.data / "errors.log").read_text())
        if os.environ.get("CHATLOG_TEST_DB"):
            self.assertIn("0 missed", self.run_("catch-up").stdout)
            seconds = lambda n: (now - timedelta(minutes=30, seconds=n)).isoformat()
            send = lambda at, origin, chars: chatlog_rows(self.env, [dict(tool="codex", session="s2", folder="/w", at=at,
                                                                         origin=origin, chars=chars, body="x")])
            self.assertEqual([send(seconds(0), "cli", 5), send(seconds(8), "log", 5), send(seconds(8), "log", 6),
                              send(seconds(50), "log", 5), send(seconds(4), "cli", 5)], [1, 0, 1, 1, 1])

    def test_offline_lines_are_kept(self):
        self.run_("install"); self.say(); FakeNeon.down = True
        self.assertNotEqual(self.run_("status").returncode, 0)
        FakeNeon.down = False
        self.assertIn("1 added", self.run_("status").stdout)
        self.assertIn("0 added", self.run_("status").stdout)

    def test_origin_is_what_the_tool_says(self):
        log = self.home / "log.jsonl"
        def codex(source):
            log.write_text(json.dumps({"payload": {"source": source}}) + "\n")
            self.say("hi", transcript_path=str(log))
        self.say("hi", tool="claude-code", env={"CLAUDE_CODE_ENTRYPOINT": "cli"}); self.say("<task-notification>x", tool="claude-code")
        self.say("hi", tool="claude-code", env={"CLAUDE_CODE_ENTRYPOINT": "sdk-cli"})
        codex("cli"); codex("exec"); codex({"subagent": "review"})
        self.assertEqual([r["origin"] for r in self.spool()], ["cli", "unknown:task-notification", "sdk-cli", "cli", "exec", "subagent"])

    def test_verbatim_prompt_but_no_credentials(self):
        self.run_("install"); self.say("password: hunter2")
        self.assertNotIn("hunter2", json.dumps(self.spool()))
        self.assertEqual(self.spool()[0]["withheld"],"possible_credential")
        self.say("Can we test the patch?")
        self.assertEqual(self.spool()[1]["body"],"Can we test the patch?")
        if os.environ.get("CHATLOG_TEST_DB"):
            return
        FakeNeon.save_text = True
        self.run_("status")
        self.say("use password: hunter2 and eyJhbGciOiJSUzI1NiIsInR5cCI6IkpXVCJ9 in /home/me/file.py please")
        self.assertNotIn("body", self.spool()[0])

    def test_codex_command_suits_the_shell(self):
        from chatlog import codex_command
        self.assertEqual(codex_command("C:\\py\\python.exe", "C:\\t\\chatlog.py", True), "C:\\py\\python.exe C:\\t\\chatlog.py hook codex")
        self.assertEqual(codex_command("C:\\Program Files\\python.exe", "C:\\O'B\\chatlog.py", True),
                         "& 'C:\\Program Files\\python.exe' 'C:\\O''B\\chatlog.py' hook codex")
        self.assertEqual(codex_command("/usr/bin/python3", "/home/a b/chatlog.py", False), "/usr/bin/python3 '/home/a b/chatlog.py' hook codex")

    def test_a_broken_hook_is_silent(self):
        r = subprocess.run([sys.executable, str(ME), "hook", "codex"], input="not json", text=True, capture_output=True, env=self.env)
        self.assertEqual((r.returncode, r.stdout, r.stderr), (0, "", ""))


if __name__ == "__main__":
    unittest.main()
