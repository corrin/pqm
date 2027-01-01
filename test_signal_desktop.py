import importlib.util
import json
import os
import secrets
import sys
import tempfile
import unittest
from contextlib import closing
from datetime import UTC, datetime, timedelta
from hashlib import pbkdf2_hmac
from pathlib import Path
from unittest.mock import patch

import httpx

import activity
import signal_desktop
from activity_watch import attempts
from collector import START

GAP = datetime(2026,12,30,tzinfo=UTC)
NOW = datetime(2027,1,1,tzinfo=UTC)
HOST = "ep-fixture.example.neon.tech"
CONFIG = dict(computer="fixture", key=f"postgres://chat_writer@{HOST}/neondb")
SQLCIPHER = importlib.util.find_spec("sqlcipher3")
MAC_READER = os.name == "posix" and importlib.util.find_spec("typedstream")


class Ingest:
    """Count inserts under the unique key of messages.sent_received."""
    def __init__(self):
        self.rows = {}

    def __call__(self, request):
        rows = json.loads(json.loads(request.content)["params"][-1])
        before = len(self.rows)
        for row in rows:
            self.rows[row["app"],row["account_id"],row["chat_id"],row["message_id"]] = row
        return httpx.Response(200, json={"rows":[{"added":len(self.rows)-before}]})


class Fixture(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.key = secrets.token_hex(32)
        for target, name, value in ((signal_desktop,"ROOT",self.root), (activity,"DATA",self.root),
                                    (signal_desktop,"DATABASE",self.root/"db.sqlite"),
                                    (signal_desktop,"running",lambda: True)):
            patcher = patch.object(target,name,value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def save_key(self, value, mode=0o600):
        path = self.root/".env"
        path.write_text(f"OTHER=1\n{signal_desktop.KEY_NAME}={value}\n")
        path.chmod(mode)


class SignalKey(Fixture):
    @unittest.skipUnless(importlib.util.find_spec("cryptography"),"cryptography is not installed")
    def test_setup_decrypts_what_electron_encrypts(self):
        from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
        import signal_key_setup
        derived = pbkdf2_hmac("sha1",b"fixture",b"saltysalt",1003,16)
        cipher = Cipher(algorithms.AES(derived),modes.CBC(b" "*16)).encryptor()
        stored = (b"v10"+cipher.update(self.key.encode()+b"\x10"*16)+cipher.finalize()).hex()
        self.assertEqual(signal_key_setup.decrypt(stored,b"fixture"),self.key)
        with self.assertRaises(ValueError):
            signal_key_setup.decrypt(stored,b"wrong")

    def test_missing_key(self):
        with self.assertRaises(signal_desktop.SignalKeyMissing):
            signal_desktop.database_key()
        self.save_key("")
        with self.assertRaises(signal_desktop.SignalKeyMissing):
            signal_desktop.database_key()

    def test_malformed_key_never_reaches_sql_or_the_error(self):
        for value in (self.key[:-1], self.key+"00", "z"*64, self.key[:-1]+"'"):
            self.save_key(value)
            with self.assertRaises(signal_desktop.SignalKeyMalformed) as caught:
                signal_desktop.database_key()
            self.assertEqual(str(caught.exception),"")

    @unittest.skipUnless(os.name=="posix","POSIX file modes")
    def test_key_file_must_be_private(self):
        self.save_key(self.key,0o644)
        with self.assertRaises(PermissionError):
            signal_desktop.database_key()

    def test_failure_outranks_the_last_success(self):
        state = {"signal":dict(checked=GAP.isoformat())}
        for error in ("SignalKeyMissing","SignalKeyMalformed","SignalKeyRejected"):
            lines = [NOW.isoformat()+" 22 background", f"signal {error} signal_desktop.py 41 "]
            self.assertEqual(attempts(state,lines)["signal"],(NOW,error))


@unittest.skipUnless(SQLCIPHER,"sqlcipher3 is not installed")
class SignalDatabase(Fixture):
    def setUp(self):
        super().setUp()
        self.save_key(self.key)
        self.db = self.create()
        self.addCleanup(self.db.close)

    def create(self):
        from sqlcipher3 import dbapi2
        db = dbapi2.connect(str(self.root/"db.sqlite"))
        db.execute(f"PRAGMA key = \"x'{self.key}'\"")
        db.execute("PRAGMA journal_mode = WAL")
        db.executescript("""
            create table conversations(id,type,name,profileName,serviceId);
            create table messages(id,sent_at,conversationId,type,sourceServiceId,body);
            insert into conversations values('chat-1','private',null,'Example','service-1');
            insert into conversations values('chat-2','group','Fixture group',null,null);
        """)
        for mid, at, chat, kind, sender in (
                ("before-cutoff",START-timedelta(days=1),"chat-1","incoming","service-1"),
                ("old",GAP-timedelta(days=10),"chat-1","incoming","service-1"),
                ("gap-in",GAP+timedelta(hours=20),"chat-1","incoming","service-1"),
                ("gap-out",GAP+timedelta(hours=21),"chat-2","outgoing",None),
                ("event",GAP+timedelta(hours=22),"chat-1","keychange",None)):
            db.execute("insert into messages values(?,?,?,?,?,'hello')",
                       (mid,int(at.timestamp()*1000),chat,kind,sender))
        db.commit()
        return db

    def collect(self, state, ingest, **options):
        def window(start, end):
            return signal_desktop.messages(max(start,START) if start else START,end)
        with httpx.Client(transport=httpx.MockTransport(ingest)) as http:
            activity.collect(http,CONFIG,state,"signal","messages",window,NOW,True,**options)

    def test_good_key_reads_both_directions(self):
        incoming, outgoing = signal_desktop.messages(GAP,NOW)
        self.assertEqual(incoming,dict(app="signal",message_id="gap-in",account_id="default",
            chat_id="chat-1",at="2026-12-30T20:00:00+00:00",chat="Example",person_id="service-1",
            person="Example",from_me=False,is_group=False,chars=5,body="hello"))
        self.assertEqual((outgoing["message_id"],outgoing["chat"],outgoing["from_me"],outgoing["is_group"]),
                         ("gap-out","Fixture group",True,True))

    def test_connection_is_read_only(self):
        from sqlcipher3 import dbapi2
        with closing(signal_desktop.connect(signal_desktop.DATABASE,self.key)) as db:
            with self.assertRaisesRegex(dbapi2.OperationalError,"readonly"):
                db.execute("delete from messages")

    def test_closed_signal_is_reopened_and_reported(self):
        with (patch.object(signal_desktop,"running",lambda: False),
              patch.object(signal_desktop.subprocess,"run") as opened,
              self.assertRaises(signal_desktop.SignalNotRunning)):
            list(signal_desktop.messages(GAP,NOW))
        self.assertEqual(opened.call_args.args[0],["/usr/bin/open","-gj","-a","Signal"])

    def test_signal_waiting_for_a_password_is_reported(self):
        self.db.close()
        with self.assertRaises(signal_desktop.SignalNotRunning):
            list(signal_desktop.messages(GAP,NOW))

    def test_wrong_key(self):
        self.save_key(secrets.token_hex(32))
        with self.assertRaises(signal_desktop.SignalKeyRejected) as caught:
            list(signal_desktop.messages(GAP,NOW))
        self.assertEqual(str(caught.exception),"")

    def test_missing_database_is_not_a_key_error(self):
        from sqlcipher3 import dbapi2
        with (patch.object(signal_desktop,"DATABASE",self.root/"absent.sqlite"),
              patch.object(signal_desktop,"require_running")):
            with self.assertRaises(dbapi2.OperationalError):
                list(signal_desktop.messages(GAP,NOW))
        self.assertFalse((self.root/"absent.sqlite").exists())

    def test_gap_is_covered_and_replay_adds_nothing(self):
        for state in ({"signal":dict(checked=GAP.isoformat())}, {}):
            ingest = Ingest()
            expected = {"gap-in","gap-out"} | (set() if state else {"old"})
            self.collect(state,ingest)
            self.assertEqual({key[-1] for key in ingest.rows},expected)
            first = dict(ingest.rows)
            self.collect(state,ingest)
            self.assertEqual(ingest.rows,first)
            self.collect(state,ingest,backfill=True)
            self.assertEqual({key[-1] for key in ingest.rows},{"old","gap-in","gap-out"})
            self.assertEqual({key:ingest.rows[key] for key in first},first)

    @unittest.skipUnless(MAC_READER,"needs fcntl and typedstream")
    def test_job_logs_only_the_error_class(self):
        import mac_activity
        ingest = Ingest()
        client = httpx.Client
        def run(value):
            self.save_key(value)
            with (patch.object(mac_activity,"DATA",self.root), patch.object(mac_activity,"HOST",HOST),
                  patch.object(mac_activity,"collector_config",return_value=CONFIG),
                  patch.object(mac_activity.httpx,"Client",
                               side_effect=lambda **k: client(transport=httpx.MockTransport(ingest))),
                  patch.object(sys,"argv",["activity","--only","signal","--send"]),
                  self.assertRaises(SystemExit) as stop):
                mac_activity.run()
            return stop.exception.code, (self.root/"runs.log").read_text()
        wrong = secrets.token_hex(32)
        for value, error in (("","SignalKeyMissing"), (wrong,"SignalKeyRejected")):
            code, log = run(value)
            self.assertEqual(code,1)
            self.assertIn(f"signal {error} signal_desktop.py",log)
            self.assertEqual(attempts({},log.splitlines())["signal"][1],error)
        self.assertFalse((self.root/"activity-state.json").exists())
        code, log = run(self.key)
        self.assertEqual(code,0)
        self.assertIn("signal 3 seen, 3 inserted",log)
        for private in (self.key,wrong,"hello","Example","Fixture group"):
            self.assertNotIn(private,log)


if __name__ == "__main__":
    unittest.main()
