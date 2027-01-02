import json
import tempfile
import time
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

import wechat_reader as wr

NOW = datetime(2027,1,2,21,40).astimezone()


def local(*parts):
    return datetime(*parts).astimezone()


class Screen:
    """A chat window four rows high. Older rows load above when the top is reached."""
    def __init__(self, chats, unread=(), load=100):
        self.data, self.unread, self.load = chats, set(unread), load
        self.clicks, self.marked, self.showing = [], [], None

    def chats(self, stop):
        return [(name,title) for name,(title,_) in self.data.items()]

    def open(self, chat):
        assert self.showing is None
        self.showing = chat
        self.rows = self.data[chat][1]
        self.first = max(0,len(self.rows)-self.load)
        self.end = len(self.rows)
        return chat in self.unread

    def close(self, chat):
        assert self.showing == chat
        self.showing = None

    def mark_unread(self, chat):
        assert self.showing is None
        self.marked.append(chat)

    def page(self):
        top = max(self.first,self.end-4)
        return {i-self.first:dict(text=self.rows[i][0],message=len(self.rows[i])>1,at=i) for i in range(top,self.end)}

    def up(self):
        if self.end-4 <= self.first:
            self.first = max(0,self.first-self.load)
        self.end = max(self.first+4,self.end-2)

    def sender(self, row):
        self.clicks.append(row["text"])
        return self.rows[row["at"]][1:]


class Reader(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.enterContext(patch.object(wr,"ROOT",Path(folder.name)/"private"))
        self.logged = self.enterContext(patch.object(wr,"log_failure"))
        clock = self.enterContext(patch.object(wr,"datetime",wraps=datetime))
        clock.now.side_effect = lambda *a: NOW
        self.stored = []

    def sync(self, screen, **k):
        before = len(self.stored)
        result = wr.sync(screen,self.stored.extend,**k)
        return result, self.stored[before:]

    def test_labels(self):
        for text,at in {"19:41":local(2027,1,2,19,41),"Yesterday 19:41":local(2027,1,1,19,41),
                        "Tuesday 19:03":local(2026,12,29,19,3),"Saturday 08:00":local(2026,12,26,8),
                        "2026-12-24 18:29":local(2026,12,24,18,29),"2026/12/29":local(2026,12,29),
                        "23:59":local(2027,1,1,23,59)}.items():
            self.assertEqual(wr.label_time(text,NOW),at,text)
        for text in ("Jo joined the group","","Mute Notifications","Jo 19:03"):
            self.assertIsNone(wr.label_time(text,NOW))

    def test_reads_back_to_the_cutoff_then_only_new_messages(self):
        rows = [("2026-12-01 10:00",),("old","left","Jo"),("Tuesday 19:03",),("hi","left","Jo"),("ok","right","Me"),
                ("ok","right","Me"),("20:14",),("bye","left","Jo")]
        chats = {"Jo":["Jo\nbye\n20:14\n",rows]}
        for load in (100,4):
            with self.subTest(load=load):
                (wr.ROOT/wr.STATE).unlink(missing_ok=True)
                (count,error),got = self.sync(Screen(chats,load=load))
                self.assertEqual((count,error),(4,None))
                self.assertEqual([(m["body"],m["from_me"],m["person"]) for m in got],
                                 [("hi",False,"Jo"),("ok",True,None),("ok",True,None),("bye",False,"Jo")])
                self.assertEqual(len({m["message_id"] for m in got}),4)
                self.assertEqual([m["at"] for m in got],sorted(m["at"] for m in got))
                self.assertIs(got[0]["is_group"],False)
        again = Screen(chats)
        self.assertEqual(self.sync(again),((0,None),[]))
        self.assertEqual(again.clicks,[])
        chats["Jo"] = ["Jo\nbye\n20:16\n",rows+[("bye","left","Jo")]]
        later = Screen(chats)
        (count,_),got = self.sync(later)
        self.assertEqual((count,[m["body"] for m in got]),(1,["bye"]))
        self.assertNotIn(got[0]["message_id"],{m["message_id"] for m in self.stored[:-1]})

    def test_old_chats_stay_closed_and_unread_chats_are_marked_again(self):
        rows = [("2026-12-01 10:00",),("20:14",),("hi","left","Jo")]
        screen = Screen({"Old":["Old\nx\n2026/02/20\n",rows],"Club":["Club\nJo: hi\n20:14\n",rows]},unread=["Club","Old"])
        (count,error),got = self.sync(screen)
        self.assertEqual((count,error,screen.marked),(1,None,["Club"]))
        self.assertTrue(got[0]["is_group"])

    def test_a_failed_chat_is_marked_unread_reported_and_read_next_time(self):
        rows = [("2026-12-01 10:00",),("20:14",),("hi","left","Jo")]
        screen = Screen({"A":["A\nhi\n20:14\n",rows],"Jo":["Jo\nhi\n20:14\n",rows]},unread=["A"])
        with patch.object(screen,"sender",side_effect=[wr.SenderUnreadable,("left","Jo")]):
            self.assertEqual(self.sync(screen)[0],(1,"ChatsUnreadable"))
        self.assertEqual(screen.marked,["A"])
        self.assertEqual(self.sync(screen)[0],(1,None))

    def test_running_out_of_time_keeps_progress(self):
        rows = [("2026-12-01 10:00",),("19:00",),("a","left","Jo"),("b","left","Jo"),("20:14",),("c","left","Jo")]
        screen = Screen({"Jo":["Jo\nc\n20:14\n",rows]})
        ticks = iter([0,0,0]+[99]*50)
        with patch.object(wr.time,"monotonic",side_effect=lambda: next(ticks)):
            self.assertEqual(self.sync(screen,seconds=10)[0],(1,"ChatsUnreadable"))
        screen = Screen(screen.data)
        self.assertEqual(self.sync(screen)[0],(2,None))
        self.assertEqual(sorted(screen.clicks),["a","b"])

    def test_a_page_that_shares_nothing_is_refused(self):
        with self.assertRaises(wr.PageLost):
            wr.place({0:dict(text="x")},{5:dict(text="y")},0)


if __name__ == "__main__":
    unittest.main()
