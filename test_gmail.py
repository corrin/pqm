import json
import tempfile
import unittest
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import httpx

import gmail

END = datetime(2027,1,2,8,tzinfo=UTC)


class Gmail(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)/"private"
        self.enterContext(patch.object(gmail,"ROOT",self.root))
        self.box = {"a":["INBOX"],"b":["SENT"],"c":["INBOX"]}
        self.sub, self.queries, self.reads, self.fail = "7", [], [], None

    def answer(self, request):
        if request.url.path.endswith("userinfo"):
            return httpx.Response(200,json=dict(sub=self.sub))
        key = request.url.path.rsplit("/",1)[1]
        if key == "messages":
            self.queries.append(request.url.params["q"])
            ids = list(self.box)
            if "pageToken" in request.url.params:
                return httpx.Response(200,json=dict(messages=[dict(id=k) for k in ids[2:]]))
            return httpx.Response(200,json=dict(messages=[dict(id=k) for k in ids[:2]],nextPageToken="x"))
        self.reads.append(key)
        if key == self.fail:
            return httpx.Response(503)
        return httpx.Response(200,json=dict(id=key,threadId="t",internalDate="1798876800000",labelIds=self.box[key],
            snippet="Tom &amp; I&#39;m",payload=dict(headers=[dict(name="From",value='"A, B" <a@x.nz>'),
                dict(name="To",value="Me <me@x.nz>, you@x.nz"),dict(name="Subject",value="Hi")])))

    def sync(self, end=END):
        stored = []
        with httpx.Client(transport=httpx.MockTransport(self.answer)) as client:
            result = gmail.sync(client,end,self.root/"gmail-sync.json",stored.extend)
        return result, stored

    def test_reads_each_message_once_and_goes_back_after_an_outage(self):
        (start,count),rows = self.sync()
        self.assertEqual((start,count),(gmail.START,3))
        self.assertEqual([r["sent"] for r in rows],[False,True,False])
        self.assertEqual((rows[0]["from_"],rows[0]["to"],rows[0]["cc"],rows[0]["snippet"]),
                         ("a@x.nz",["me@x.nz","you@x.nz"],[],"Tom & I'm"))
        self.box["d"] = ["INBOX"]
        later = END+timedelta(days=9)
        (start,count),rows = self.sync(later)
        self.assertEqual((start,[r["id"] for r in rows]),(END-gmail.OVERLAP,["d"]))
        self.assertIn(f"after:{int(start.timestamp())} ",self.queries[-1])

    def test_a_failed_read_is_repeated_next_time(self):
        self.fail = "c"
        with self.assertRaises(httpx.HTTPStatusError):
            self.sync()
        self.fail = None
        self.assertEqual(self.sync()[0],(gmail.START,3))

    def test_another_account_is_refused(self):
        self.sync()
        self.sub = "8"
        with self.assertRaises(PermissionError):
            self.sync()

    def test_failure_is_reported(self):
        sent = []
        writer = type("W",(),dict(send=lambda self,*a: sent.append(a)))()
        with patch.object(gmail,"connect",side_effect=PermissionError), patch.object(gmail,"log_failure",return_value="PermissionError"), \
                self.assertRaises(RuntimeError):
            gmail.collect(writer,["me@x.nz"],END)
        self.assertEqual(sent[0][3][3],"PermissionError")

    def test_one_failed_mailbox_does_not_stop_the_other_or_look_healthy(self):
        sent, used = [], []
        writer = type("W",(),dict(send=lambda self,*a: sent.append(a)))()
        @contextmanager
        def connect(account, mail_only):
            used.append((account,mail_only))
            if not mail_only:
                raise PermissionError
            yield SimpleNamespace(client=None)
        with patch.object(gmail,"connect",connect), patch.object(gmail,"log_failure",return_value="PermissionError"), \
                patch.object(gmail,"sync",return_value=(END,4)) as sync, self.assertRaises(RuntimeError):
            gmail.collect(writer,["me@x.nz","two@x.nz"],END)
        self.assertEqual(used,[("me@x.nz",False),("two@x.nz",True)])
        self.assertEqual(sync.call_args.args[2].name,"gmail-sync-two@x.nz.json")
        self.assertEqual((len(sent),sent[0][3][2:]),(1,[4,"PermissionError"]))


if __name__ == "__main__":
    unittest.main()
