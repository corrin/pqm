"""Send invented rows through the collectors' own code to the rehearsal server that server/test.sh starts.

It writes rows, so never point it at the real database."""
import asyncio
import json
import os
import ssl
import subprocess
import sys
import tempfile
import unittest
from datetime import UTC, datetime
from pathlib import Path

import httpx
from fastmcp import Client
from fastmcp.client.transports import StreamableHttpTransport

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent)]
DATA = Path(tempfile.mkdtemp(dir=os.environ["PQM_RUN"]))
os.environ["PQM_DATA_DIR"] = os.environ["CHATLOG_DATA"] = str(DATA)
key = subprocess.run(["python3", HERE / "machine.py", "add", "client", "pqm_collector", "pqm_prompts"],
                     capture_output=True, text=True, check=True).stdout.strip()
for name, value in (("profile", dict(database_host="localhost")), ("config", dict(computer="client", key=key))):
    path = DATA / (name + ".json")
    path.write_text(json.dumps(value))
    path.chmod(0o600)

import activity
import chatlog
import connector
import mail_import
from collector import START, Writer, call
from job_brief import brief


def count(table, where="true"):
    return int(subprocess.run(["psql", "-XAtd", "pqm", "-c", f"select count(*) from {table} where {where}"],
                              capture_output=True, text=True, check=True).stdout)


class Clients(unittest.TestCase):
    def setUp(self):
        self.client = httpx.Client(verify=ssl.create_default_context(cafile=os.environ["PQM_CA"]), trust_env=False)
        self.addCleanup(self.client.close)
        self.writer = Writer(self.client)

    def test_a_replay_adds_nothing(self):
        now = datetime.now(UTC).isoformat()
        screen = [[str(n), now, "example.org", "Example", None, 5, None, None, None, "ünïcode 好", None, ["a"]] for n in range(600)]
        message = dict(app="signal", message_id="c1", at=now, account_id="me", chat_id="c", person_id="p", from_me=False, chars=2, body="hi")
        prompt = dict(tool="codex", session="c1", folder="/w", at=now, origin="cli", chars=2, body="it's \"quoted\" \\ 好")
        reply = dict(tool="codex", session="c1", at=now, answer_id="1", origin="stop", body="done")
        email = dict(account="a", id="c1", thread_id="t", email_ts=now, from_="Jo", to=["a, b"], cc=[], sent=False, subject="S", snippet=None)
        item = dict(topic="t", source_id="chat", message_id="m", sent_at="2026-12-20T02:00:00Z", body="b", basis="conversation")
        for first in (True, False):
            self.writer.scan("chrome/Default", "Chrome", "screen", iter(screen), START, datetime.now(UTC))
            self.assertEqual(activity.send(self.client, dict(computer="client", key=key), "messages", [message]), int(first))
            self.assertEqual(chatlog.send([dict(prompt), dict(reply)]), 2 if first else 0)
            self.assertEqual(call(self.client, key, "activity.email_batch", dict(batch=mail_import.email_batch([email]))), int(first))
            self.assertEqual(call(self.client, key, "collector.chat_batch", dict(p="chatgpt", d="2026-12-20", batch=[item])), 1)
            self.assertIsNone(call(self.client, key, "collector.register_chrome",
                                   dict(m=self.writer.machine, s="chrome/Default", local_ids="{" + "ab" * 12 + "," + "cd" * 12 + "}",
                                        devices={"ef" * 12: ["iPhone", "iOS", "phone"]})))
        self.assertEqual(count("collector.screen", f"machine='{self.writer.machine}'"), 600)
        self.assertEqual(count("collector.scans", f"machine='{self.writer.machine}' and samples=600 and error is null"), 2)
        self.assertEqual(count("ai_chats.messages", "body = 'it''s \"quoted\" \\ 好'"), 1)
        self.assertEqual(count("collector.chrome_devices"), 3)

    def test_an_error_names_the_status_and_loses_nothing(self):
        bad = dict(computer="client", key=key)
        with self.assertRaises(httpx.HTTPStatusError) as caught:
            activity.send(self.client, bad, "unknown", [{}])
        self.assertEqual(caught.exception.response.status_code, 400)
        queue = DATA / "spool.jsonl"
        queue.write_text(json.dumps(dict(tool="codex", session="c2", folder="", at=datetime.now(UTC).isoformat(), origin="cli", chars=1)) + "\n")
        good = (DATA / "config.json").read_text()
        (DATA / "config.json").write_text(json.dumps(dict(computer="client", key=key[:-30] + "x" + key[-29:])))
        try:
            with self.assertRaises(RuntimeError):
                chatlog.flush()
        finally:
            (DATA / "config.json").write_text(good)
        self.assertEqual(len(list(DATA.glob("sending-*.jsonl"))), 1)
        self.assertEqual(chatlog.flush(), 1)
        self.assertEqual(list(DATA.glob("sending-*.jsonl")), [])

    def test_the_brief_is_readable(self):
        self.assertIn("status", chatlog.ask(key, "ai_chats.job_brief", {"p_computer": "client"}))

    def test_the_connector_answers_its_key(self):
        async def ask():
            async with Client(StreamableHttpTransport(f"https://{os.environ['PQM_HOST']}/mcp", auth=os.environ["PQM_AGENT_KEY"])) as mcp:
                return [tool.name for tool in await mcp.list_tools()], (await mcp.call_tool("run_sql", {"sql": "select 7 as n"})).data
        tools, rows = asyncio.run(ask())
        self.assertEqual(tools, ["run_sql"])
        self.assertEqual(len(rows), 1)

    def test_the_connector_runs_sql_as_the_agent(self):
        run = lambda sql: asyncio.run(connector.run_sql(sql))
        self.assertEqual(run("select 1 as a; select current_user::text as u, date '2026-12-20' as d"),
                         [{"u": "pqm_agent", "d": datetime(2026, 12, 20).date()}])
        run("insert into nudges (about, said) values ('client test', 'x')")
        self.assertEqual(count("nudges", "about = 'client test'"), 1)
        with self.assertRaisesRegex(connector.ToolError, "permission denied"):
            run("insert into nudges (about, said) values ('rolled back', 'x'); delete from nudges")
        self.assertEqual(count("nudges", "about = 'rolled back'"), 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
