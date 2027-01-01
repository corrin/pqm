import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import patch

import signal_cli
from activity_watch import attempts

ME, FRIEND = "me-uuid", "friend-uuid"
AT = 1798790400000
START, END = datetime(2026,12,1,tzinfo=UTC), datetime(2027,2,1,tzinfo=UTC)


def incoming(offset=0, **data):
    return dict(sourceUuid=FRIEND,sourceName="Friend",timestamp=AT+offset,
                dataMessage=dict(timestamp=AT+offset,**data))


def outgoing(offset=0, destination=FRIEND, **data):
    return dict(sourceUuid=ME,sourceName="Me",timestamp=AT+offset,
                syncMessage=dict(sentMessage=dict(destinationUuid=destination,timestamp=AT+offset,**data)))


def parse(*envelopes, chats=None):
    return list(signal_cli.parse([json.dumps(dict(envelope=e)) for e in envelopes], chats or {}))


class Parse(unittest.TestCase):
    def test_received_and_sent_messages_share_the_stored_chat(self):
        chats = {FRIEND:dict(id="stored-chat",name="Old name")}
        got, sent = parse(incoming(message="hi"), outgoing(5,message="hello"), chats=chats)
        self.assertEqual((got["chat_id"],got["person_id"],got["from_me"],got["body"],got["is_group"]),
                         ("stored-chat",FRIEND,False,"hi",False))
        self.assertEqual((sent["chat_id"],sent["person_id"],sent["from_me"],sent["chat"],sent["chars"]),
                         ("stored-chat",ME,True,"Friend",5))
        self.assertEqual(sent["message_id"],f"{ME}:{AT+5}")
        self.assertEqual(got["at"],"2027-01-01T08:00:00+00:00")

    def test_groups_and_attachments(self):
        group = dict(groupId="group-id",groupName="Family",type="DELIVER")
        row, = parse(outgoing(destination=None,groupInfo=group,attachments=[{"id":"x"}]))
        self.assertEqual((row["chat_id"],row["chat"],row["is_group"],row["chars"]),("group-id","Family",True,None))
        self.assertNotIn("body",row)

    def test_everything_that_is_not_a_message_is_skipped(self):
        self.assertEqual(parse(
            dict(sourceUuid=FRIEND,timestamp=AT,typingMessage={"action":"STARTED"}),
            dict(sourceUuid=FRIEND,timestamp=AT,receiptMessage={"isRead":True}),
            dict(sourceUuid=ME,timestamp=AT,syncMessage={"readMessages":[{"timestamp":AT}]}),
            dict(sourceUuid=ME,timestamp=AT,syncMessage={"sentMessage":{"destinationUuid":FRIEND,"editMessage":{}}}),
            dict(sourceUuid=None,timestamp=AT),
            incoming(message=None,reaction={"emoji":"x"}),
            incoming(message=None,isExpirationUpdate=True)), [])

    def test_possible_credentials_are_withheld(self):
        row, = parse(incoming(message="password: hunter2"))
        self.assertEqual(row["withheld"],"possible_credential")
        self.assertNotIn("body",row)


class Receive(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.file = Path(folder.name)/"received.jsonl"
        for name, value in (("RECEIVED",self.file),("CHATS",Path(folder.name)/"chats.json")):
            patcher = patch.object(signal_cli,name,value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def run_with(self, *envelopes, code=0):
        def run(command, stdout, **_):
            stdout.write("".join(json.dumps(dict(envelope=e))+"\n" for e in envelopes).encode())
            return subprocess.CompletedProcess(command,code)
        with (patch.object(signal_cli.shutil,"which",lambda *_,**__: "signal-cli"),
              patch.object(signal_cli.subprocess,"run",run)):
            return list(signal_cli.messages(START,END))

    def test_later_runs_replay_the_same_rows(self):
        first = self.run_with(incoming(message="one"))
        self.assertEqual(self.run_with(),first)
        self.assertEqual([r["body"] for r in self.run_with(outgoing(9,message="two"))],["one","two"])
        if os.name == "posix":
            self.assertEqual(self.file.stat().st_mode & 0o777,0o600)

    def test_a_failed_receive_keeps_what_arrived_and_reports(self):
        with self.assertRaises(signal_cli.SignalReceiveFailed):
            self.run_with(incoming(message="kept"),code=1)
        self.assertEqual([r["body"] for r in self.run_with()],["kept"])

    def test_missing_program_is_reported(self):
        with (patch.object(signal_cli.shutil,"which",lambda *_,**__: None),
              self.assertRaises(signal_cli.SignalCliMissing)):
            list(signal_cli.messages(START,END))


@unittest.skipUnless(os.name=="posix" and importlib.util.find_spec("typedstream"),"needs fcntl and typedstream")
class Job(unittest.TestCase):
    def test_job_logs_only_the_error_class(self):
        import mac_activity
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            host = "ep-fixture.example.neon.tech"
            with (patch.object(mac_activity,"DATA",root), patch.object(mac_activity,"HOST",host),
                  patch.object(mac_activity,"collector_config",
                               return_value=dict(computer="x",key=f"postgres://chat_writer@{host}/neondb")),
                  patch.object(signal_cli.shutil,"which",lambda *_,**__: None),
                  patch.object(sys,"argv",["activity","--only","signal","--send"]),
                  self.assertRaises(SystemExit) as stop):
                mac_activity.run()
            log = (root/"runs.log").read_text()
        self.assertEqual(stop.exception.code,1)
        self.assertIn("signal SignalCliMissing signal_cli.py",log)
        self.assertEqual(attempts({},log.splitlines())["signal"][1],"SignalCliMissing")


if __name__ == "__main__":
    unittest.main()
