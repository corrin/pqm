import json
import sqlite3
import tempfile
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace as Obj
from unittest.mock import Mock, patch

import httpx
import activity as a
import chrome_history as ch

START = datetime(2026,12,20,11,tzinfo=UTC)
END = START + timedelta(days=1)


class Activity(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def test_beeper(self):
        client = Mock()
        client.chats.retrieve.return_value = Obj(title="Chat",type="group",
            participants=Obj(items=[Obj(id="user42",full_name="Someone")]))
        def msg(at, mine, deleted=False):
            return Obj(id=str(at),chat_id="thread",account_id="a",timestamp=at,
                       text="private",sender_id="me" if mine else "user42",sender_name=None,
                       is_sender=mine,is_deleted=deleted,is_hidden=False)
        client.messages.search.return_value = [msg(START,True),msg(END,True),
            msg(START+timedelta(seconds=1),False),msg(START,True,True)]
        rows = list(a.beeper(client,"a","discord",START,END))
        self.assertEqual([r["from_me"] for r in rows],[True,False])
        self.assertEqual((rows[1]["person"],rows[1]["person_id"]),("Someone","user42"))
        self.assertTrue(rows[0]["is_group"])
        self.assertEqual(rows[0]["chars"],7)
        self.assertNotIn("private",json.dumps(rows))
        client.chats.retrieve.assert_called_once_with("thread")

    def test_bubbles(self):
        def api(req):
            offset = int(req.url.params["offset"])
            page = [dict(guid="g",dateCreated=int(START.timestamp()*1000),isFromMe=False,
                         handle=dict(address="number"),chats=[dict(guid="iMessage;-;number")],text="private")]
            return httpx.Response(200,json={"data":page[offset:]})
        with httpx.Client(transport=httpx.MockTransport(api)) as http:
            row, = a.bluebubbles(http,START,END,"https://kitchen.example","password")
            self.assertEqual(row["person_id"],"number")
            self.assertFalse(row["is_group"])
            self.assertNotIn("private",str(row))
            with self.assertRaises(ValueError):
                list(a.bluebubbles(http,START,END,"http://remote.example","password"))

    def history(self, profile, modern):
        path = self.root/profile/"History"
        path.parent.mkdir()
        db = sqlite3.connect(path)
        db.executescript("""create table visits(id,url,visit_time);
            create table urls(id,url,title);
            insert into urls values(1,'https://example.org/private?token=x','News https://secret.nz/private');
            insert into urls values(2,'https://login.asb.co.nz/account','bank');
            insert into urls values(3,'https://a.ignore.me','omit');""")
        t = (START-ch.EPOCH)//timedelta(microseconds=1)
        for i in range(1,4):
            db.execute("insert into visits values(?,?,?)",(i,i,t+i))
        if modern:
            db.executescript("""alter table visits add column visit_duration;
                alter table visits add column originator_cache_guid;
                update visits set visit_duration=97000000,originator_cache_guid='device1';
                create table context_annotations(visit_id,total_foreground_duration);
                insert into context_annotations values(1,3200000);""")
        db.commit()
        db.close()
        return path

    def test_profiles(self):
        old = self.history("Default",False)
        modern = self.history("Profile 2",True)
        self.assertEqual(ch.profiles(self.root),[old,modern])
        for p in (old,modern):
            row, = ch.visits(p,START,END,["ignore.me"])
            self.assertEqual(row["site"],"example.org")
            self.assertNotIn("private",str(row))
            self.assertEqual(row["at"],(START+timedelta(microseconds=1)).isoformat())
            self.assertEqual((row["seconds_open"], row["seconds_in_front"], row["from_device"]),
                             (97,3,"device1") if p==modern else (None,None,None))
        self.assertEqual([ch.seconds(v) for v in (None,-1000000,0)],[None,None,0])
        self.assertEqual(list(ch.visits(old,END,END+timedelta(days=1))),[])
        self.assertEqual(ch.site_of("https://notasb.co.nz",ch.SKIP),"notasb.co.nz")

    def test_failed_upload_replays_full_window(self):
        starts, calls = [], []
        def api(req):
            machine, feed, records = json.loads(req.content)["params"]
            self.assertEqual((machine,feed),("test","chrome"))
            calls.append(len(json.loads(records)))
            return httpx.Response(503 if len(calls)==2 else 200,json={"rows":[{"added":0}]})
        def read(start,end):
            starts.append(start)
            return iter([dict(at=START.isoformat())]*501)
        state = {}
        with patch.object(a,"DATA",self.root), httpx.Client(transport=httpx.MockTransport(api)) as http:
            args = (http,dict(key="postgres://writer@ep-test.us-west-2.aws.neon.tech/db",computer="test"),
                    state,"chrome/Default","chrome",read,END,True)
            with self.assertRaises(httpx.HTTPStatusError):
                a.collect(*args)
            self.assertEqual(state,{})
            a.collect(*args)
            a.collect(*args)
            self.assertEqual(starts,[None,None,END-timedelta(days=4)])
            self.assertEqual(calls,[500,1]*3)
            self.assertEqual(state["chrome/Default"]["newest"],START.isoformat())
