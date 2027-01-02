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

import httpx

import activity
import signal_cli
from pqm_profile import PROFILE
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

    def test_messages_wait_until_uploaded_then_leave_no_copy(self):
        first = self.run_with(incoming(message="one"))
        self.assertEqual(self.run_with(),first)
        if os.name == "posix":
            self.assertEqual(self.file.stat().st_mode & 0o777,0o600)
        signal_cli.uploaded()
        self.assertFalse(self.file.exists())
        self.assertEqual([r["body"] for r in self.run_with(outgoing(9,message="two"))],["two"])

    def test_a_message_delayed_past_the_window_is_still_uploaded(self):
        self.assertEqual(len(self.run_with(incoming(-90*86400000,message="late"))),1)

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
    def collect(self, status, *options):
        import mac_activity
        client = httpx.Client
        def neon(request):
            return httpx.Response(status,json={"rows":[{"r":1}]})
        def receive(command, stdout, **_):
            stdout.write((json.dumps(dict(envelope=incoming(message="private words")))+"\n").encode())
            return subprocess.CompletedProcess(command,0)
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            host = "ep-fixture.example.neon.tech"
            with (patch.object(mac_activity,"DATA",root), patch.object(activity,"DATA",root),
                  patch.dict(PROFILE,neon_host=host),
                  patch.object(mac_activity,"collector_config",
                               return_value=dict(computer="x",key=f"postgres://chat_writer@{host}/neondb")),
                  patch.object(mac_activity.httpx,"Client",
                               side_effect=lambda **_: client(transport=httpx.MockTransport(neon))),
                  patch.object(signal_cli,"RECEIVED",root/"received.jsonl"),
                  patch.object(signal_cli,"CHATS",root/"chats.json"),
                  patch.object(signal_cli.shutil,"which",lambda *_,**__: "signal-cli"),
                  patch.object(signal_cli.subprocess,"run",receive),
                  patch.object(sys,"argv",["activity","--only","signal",*options]),
                  self.assertRaises(SystemExit) as stop):
                mac_activity.run()
            self.assertNotIn("private words",(root/"runs.log").read_text())
            return stop.exception.code, (root/"received.jsonl").exists()

    def test_the_copy_goes_only_after_neon_confirms(self):
        self.assertEqual(self.collect(200,"--send"),(0,False))
        self.assertEqual(self.collect(500,"--send"),(1,True))
        self.assertEqual(self.collect(200),(0,True))

    def test_job_logs_only_the_error_class(self):
        import mac_activity
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            host = "ep-fixture.example.neon.tech"
            with (patch.object(mac_activity,"DATA",root), patch.dict(PROFILE,neon_host=host),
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
