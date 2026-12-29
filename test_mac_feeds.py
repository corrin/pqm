import json
import sqlite3
import tempfile
import unittest
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from zipfile import ZipFile

from activity_watch import attempts, due
from pqm_collector import keep_display_awake, window
from collector import START, APPLE
from facebook_feed import fact, flush, profile_label
from facebook_session import messenger_open
from local_imports import discord, whatsapp


class Feeds(unittest.TestCase):
    def setUp(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.path = Path(td.name)/"data"

    def test_morning_slots(self):
        for job,minute in (("collector",25),("activity",15),("imports",35)):
            tick = START+timedelta(hours=5,minutes=minute)
            self.assertNotEqual(window(job,tick-timedelta(seconds=1)),window(job,tick))
            self.assertEqual(window(job,tick),window(job,tick+timedelta(minutes=2)))

    def test_display_sleep_follows_ac_and_opt_in(self):
        with patch('pqm_collector.ROOT',self.path.parent), patch('pqm_collector.subprocess.check_output') as power, \
                patch('pqm_collector.subprocess.Popen') as start:
            self.assertIsNone(keep_display_awake(None))
            power.assert_not_called()
            (self.path.parent/'keep-display-awake-on-ac').touch()
            power.return_value = b"Now drawing from 'AC Power'"
            proc = keep_display_awake(None)
            proc.poll.return_value = None
            self.assertIs(keep_display_awake(proc),proc)
            start.assert_called_once()
            power.return_value = b"Now drawing from 'Battery Power'"
            keep_display_awake(proc)
            proc.terminate.assert_called_once()

    def test_signal_failure_and_recovery(self):
        state = {k:dict(checked=START.isoformat()) for k in ("apple","signal","calls")}
        now = START+timedelta(minutes=1)
        lines = [now.isoformat()+" 22 background","Signal Keychain status -25320",
                 "signal PermissionError mac_activity.py 88 "]
        scans = attempts(state,lines)
        self.assertEqual(scans["signal"],(now,"Keychain-25320"))
        self.assertIsNone(scans["calls"][1])
        self.assertTrue(due(scans,now+timedelta(minutes=10)))
        state["signal"]["checked"] = (now+timedelta(seconds=1)).isoformat()
        self.assertFalse(due(attempts(state,lines),now+timedelta(minutes=10)))

    def test_messenger_tab(self):
        pages = [SimpleNamespace(url="https://www.facebook.com/"),
                 SimpleNamespace(url="https://example.org/messages/"),
                 SimpleNamespace(url="https://www.facebook.com/messages-other")]
        self.assertFalse(messenger_open(pages))
        pages.append(SimpleNamespace(url="https://www.facebook.com/messages/t/42"))
        self.assertTrue(messenger_open(pages))

    def test_profile_matches_exact_id(self):
        profile = dict(idUser=42,nameUser="Jo",urlProfile="private")
        self.assertEqual(profile_label("12","42",profile),dict(account_id="12",user_id="42",name="Jo"))
        with self.assertRaises(ValueError):
            profile_label("12","4",profile)

    def test_messenger(self):
        msg = dict(senderId=12,threadId=42,id="mid.1",text="Thanks",timestampMs=int(START.timestamp()*1000),
                   attachments=[dict(url="secret")])
        for kind in ("message","e2eeMessage"):
            row = fact("12",dict(type=kind,data=msg))
            self.assertNotIn("secret",json.dumps(row))
            self.assertEqual(row["body"],"Thanks")
            self.assertEqual((row["from_me"],row["chars"],row["chat_id"]),(True,6,"42"))
        self.assertIsNone(fact("12",dict(type="typing",data=msg)))
        with self.assertRaises(ValueError):
            fact("12",dict(type="message",data=dict(msg,senderId=0)))

    def test_offline_replay(self):
        db=sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        db.execute("create table pending(payload text)")
        db.execute("insert into pending values('{}')")
        db.commit()
        with patch("facebook_feed.send",side_effect=OSError), self.assertRaises(OSError):
            flush(db,None,None)
        with patch("facebook_feed.send",return_value=0):
            self.assertEqual(flush(db,None,None),1)
            self.assertEqual(flush(db,None,None),0)

    def test_discord(self):
        mid = str((int(START.timestamp()*1000)-1420070400000)<<22)
        with ZipFile(self.path,"w") as z:
            z.writestr("Account/user.json",json.dumps(dict(id="12",username="name",email="secret")))
            z.writestr("Messages/c56/channel.json",json.dumps(dict(id="56",type=1)))
            z.writestr("Messages/c56/messages.json",json.dumps([dict(ID=mid,Contents="Thanks")]))
        row, = discord(self.path,START,START+timedelta(days=1))
        self.assertNotIn("secret",json.dumps(row))
        self.assertEqual((row["message_id"],row["chars"],row["from_me"]),(mid,6,True))
        self.assertEqual(row["body"],"Thanks")

    def test_whatsapp(self):
        db = sqlite3.connect(self.path)
        db.executescript("""
            create table ZWAMESSAGE(ZSTANZAID,ZMESSAGEDATE,ZCHATSESSION,ZISFROMME,ZFROMJID,
                                    ZTEXT,ZGROUPMEMBER,ZMESSAGETYPE);
            create table ZWACHATSESSION(Z_PK,ZCONTACTJID,ZPARTNERNAME);
            create table ZWAGROUPMEMBER(Z_PK,ZMEMBERJID);
            insert into ZWACHATSESSION values(1,'1@g.us','group');
            insert into ZWAGROUPMEMBER values(2,'3@lid');
        """)
        db.execute("insert into ZWAMESSAGE values('m',?,1,0,null,'Thanks',2,0)",((START-APPLE).total_seconds(),))
        db.commit()
        db.close()
        row, = whatsapp(self.path,START,START+timedelta(seconds=1))
        self.assertNotIn("secret",json.dumps(row))
        self.assertEqual((row["person_id"],row["chars"],row["is_group"]),("3@lid",6,True))
        self.assertEqual(row["body"],"Thanks")
        self.assertEqual(list(whatsapp(self.path,START-timedelta(days=1),START)),[])
