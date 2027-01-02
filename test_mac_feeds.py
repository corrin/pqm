import json
import sqlite3
import tempfile
import unittest
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

from activity_watch import attempts
from pqm_collector import keep_display_awake, retry_delay, window
from collector import START, APPLE
from facebook_feed import flush
from local_imports import discord, whatsapp


class Feeds(unittest.TestCase):
    def test_wechat_counts_placeholders_separately_from_empty_lists(self):
        import sys
        from unittest.mock import MagicMock
        with patch.dict(sys.modules,AppKit=MagicMock(),ApplicationServices=MagicMock()):
            import wechat
            root = {"AXWindows":[{"AXRole":"AXWindow","AXChildren":[
                {"AXIdentifier":"session_list","AXChildren":[{"AXIdentifier":"virtual_cell"}]},
                {"AXIdentifier":"chat_message_list","AXChildren":[]}]}]}
            root["AXChildren"] = [root]
            with patch.object(wechat,"NSRunningApplication") as apps, \
                    patch.object(wechat,"AXUIElementCreateApplication",return_value=root), \
                    patch.object(wechat,"AXUIElementSetMessagingTimeout"), \
                    patch.object(wechat,"attr",dict.get):
                apps.runningApplicationsWithBundleIdentifier_.return_value = [MagicMock()]
                info = wechat.inspect()
                self.assertEqual(info["counts"]["session_list_children"],1)
                self.assertEqual(info["counts"]["session_list_virtual_cells"],1)
                self.assertEqual(info["counts"].get("chat_message_list_children"),0)
                self.assertNotIn("bubble",info["counts"])
                self.assertFalse(info["truncated"])
                root["AXWindows"] = [root]
                self.assertEqual(wechat.inspect(),{"state":"WeChatWindowHidden"})

    def test_wechat_reads_only_when_its_chats_are_visible(self):
        import sys
        from unittest.mock import MagicMock
        with patch.dict(sys.modules,AppKit=MagicMock(),ApplicationServices=MagicMock()):
            import wechat
            with patch.object(wechat,"AXIsProcessTrustedWithOptions",return_value=True), \
                    patch.object(wechat,"publish"), patch.object(wechat,"close_extras"), \
                    patch.object(wechat,"read_messages",return_value=None) as read, \
                    patch.object(wechat,"inspect") as inspect:
                inspect.return_value = {"state":"WeChatWindowHidden"}
                self.assertEqual(wechat.check(),"WeChatWindowHidden")
                inspect.return_value = dict(state="Inspected",lists=["chat_message_list"],counts={})
                self.assertEqual(wechat.check(),"WeChatMessageViewUnavailable")
                read.assert_not_called()
                inspect.return_value["lists"] = ["chat_message_list","session_list"]
                self.assertIsNone(wechat.check())
                read.return_value = "ChatsUnreadable"
                self.assertEqual(wechat.check(),"ChatsUnreadable")
                read.return_value = None
                inspect.return_value = dict(state="Inspected",lists=[],
                                            counts={"login_screen":1},truncated=False)
                closed = inspect.return_value
                opened = dict(state="Inspected",lists=["session_list"],counts={},truncated=False)
                with patch.object(wechat,"resume") as resume:
                    for after,result in ((closed,"SignInRequired"),(opened,None)):
                        inspect.side_effect = [closed,after]
                        self.assertEqual(wechat.check(),result)
                self.assertEqual(resume.call_count,2)
            press = {"about":"close-about","chats":"close-chats"}
            values = {"AXWindows":["about","chats"]}
            with patch.object(wechat,"attr",side_effect=lambda n,k: press[n] if k=="AXCloseButton" else values.get(k)), \
                    patch.object(wechat,"find",side_effect=lambda w,_: w if w==["chats"] else None), \
                    patch.object(wechat,"AXUIElementPerformAction") as act, \
                    patch.object(wechat.NSRunningApplication,"runningApplicationsWithBundleIdentifier_",return_value=[MagicMock()]):
                wechat.close_extras()
                act.assert_called_once_with("close-about","AXPress")

    def setUp(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.path = Path(td.name)/"data"

    def test_morning_slots(self):
        for job,minute in (("collector",5),("activity",35),("imports",35)):
            tick = START+timedelta(hours=5,minutes=minute)
            self.assertNotEqual(window(job,tick-timedelta(seconds=1)),window(job,tick))
            self.assertEqual(window(job,tick),window(job,tick+timedelta(minutes=2)))

    def test_activity_uploads_every_ten_minutes_and_retries_in_five(self):
        noon = START+timedelta(hours=12,minutes=5)
        self.assertEqual(6,len({window("activity",noon+timedelta(minutes=m)) for m in range(60)}))
        self.assertEqual([300,300,None],[retry_delay(job,noon) for job in ("activity","collector","imports")])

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

    def test_messages_failure_and_recovery(self):
        state = {k:dict(checked=START.isoformat()) for k in ("apple","signal","calls")}
        now = START+timedelta(minutes=1)
        lines = [now.isoformat()+" 22 background",
                 "apple PermissionError mac_activity.py 88 "]
        scans = attempts(state,lines)
        self.assertEqual(scans["apple"],(now,"PermissionError"))
        self.assertIsNone(scans["calls"][1])
        state["apple"]["checked"] = (now+timedelta(seconds=1)).isoformat()
        self.assertIsNone(attempts(state,lines)["apple"][1])

    def test_activity_snapshot_starts_at_complete_header(self):
        import activity_watch
        with tempfile.TemporaryDirectory() as folder, patch.object(activity_watch, 'ROOT', Path(folder)):
            log = Path(folder)/'runs.log'
            header = START.isoformat()+' 22 background\n'
            error = 'apple PermissionError mac_activity.py 88\n'
            for prefix in ['x\n', header[:-15]]:
                fragment = '' if prefix.endswith('\n') else header[-15:]
                tail = fragment + header + error
                log.write_bytes((prefix+tail.ljust(32768)).encode())
                self.assertEqual(activity_watch.snapshot()['apple'], (START,'PermissionError'))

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
