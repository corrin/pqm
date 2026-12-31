import json
import sqlite3
import tempfile
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import patch

import httpx
import activity as a
import mail_import
import mac_contacts
from local_imports import ingest
from source_text import wording
from mail_import import email_batch

START = datetime(2026,12,20,11,tzinfo=UTC)
END = START + timedelta(days=1)


class Activity(unittest.TestCase):
    def test_label_and_message_uploads(self):
        requests = []
        def api(req):
            self.assertEqual(str(req.url), "https://api.region.neon.tech/sql")
            self.assertEqual(req.headers["Neon-Connection-String"], config["key"])
            requests.append(json.loads(req.content))
            return httpx.Response(200, json={"rows": [{"added": "1"}]})
        config = dict(key="postgres://writer@ep-test.region.neon.tech/db", computer="test")
        with httpx.Client(transport=httpx.MockTransport(api)) as client:
            for feed, fn in [("names", "label_handles"), ("facebook_names", "label_facebook")]:
                self.assertEqual(a.send(client, config, feed, [1]), 1)
                self.assertEqual(requests.pop(), dict(query=f"select activity.{fn}($1,$2::jsonb) as added",
                                                      params=["test", "[1]"]))
            with self.assertRaises(ValueError):
                a.send(client, dict(config, key="postgres://writer@example.org/db"), "messages", [])
            self.assertEqual(ingest(client, config, list(range(501))), 501)
            self.assertEqual([len(json.loads(r["params"][-1])) for r in requests], [500, 1])

    def test_mail_batches_and_destination(self):
        sizes = []
        def api(req):
            size = len(json.loads(json.loads(req.content)["params"][0]))
            sizes.append(size)
            return httpx.Response(200, json={"rows": [{"n": str(size)}]})
        host = "ep-test.region.neon.tech"
        config = dict(key=f"postgres://other@{host}/neondb")
        row = dict(account="a", id="1", thread_id="t", email_ts=START.isoformat(),
                   from_="Jo", to=[], cc=[], sent=False, subject="Hello", snippet=None)
        client = httpx.Client(transport=httpx.MockTransport(api))
        with (patch.object(mail_import, "HOST", host),
              patch.object(mail_import, "config", return_value=config),
              patch("mail_import.httpx.Client", return_value=client) as factory):
            with self.assertRaises(ValueError):
                mail_import.upload([row])
            factory.assert_not_called()
            config["key"] = f"postgres://chat_writer@{host}/neondb"
            self.assertEqual(mail_import.upload(iter([row] * 101)), 101)
        self.assertEqual(sizes, [100, 1])

    def test_source_wording(self):
        text = "Ask Jo to test this.\ncall_" + "abc1"*8
        self.assertEqual(wording(text), {"body":text})
        for secret in ("password: test123", "Your verification code is 345678",
                       "https://example.com/?token=abc", "api_key=abcdef", "Bearer abcdefghi"):
            self.assertEqual(wording(secret), {"withheld":"possible_credential"})

    def test_mail_preserves_sender_and_snippet(self):
        row = dict(account="a",id="1",thread_id="t",email_ts=START.isoformat(),
                   from_="Rita",to=["Lee"],cc=[],sent=False,subject="Lunch?",snippet="See you at 12")
        self.assertEqual(email_batch([row]),[row])
        redacted, = email_batch([dict(row,snippet="Your one-time code is 123456")])
        self.assertNotIn("snippet",redacted)
        self.assertEqual(redacted["subject"],"Lunch?")
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def test_failed_upload_replays_full_window(self):
        starts, calls = [], []
        def api(req):
            machine, feed, records = json.loads(req.content)["params"]
            self.assertEqual((machine,feed),("test","messages"))
            calls.append(len(json.loads(records)))
            return httpx.Response(503 if len(calls)==2 else 200,json={"rows":[{"added":0}]})
        def read(start,end):
            starts.append(start)
            return iter([dict(at=START.isoformat())]*501)
        state = {}
        with patch.object(a,"DATA",self.root), httpx.Client(transport=httpx.MockTransport(api)) as http:
            args = (http,dict(key="postgres://writer@ep-test.us-west-2.aws.neon.tech/db",computer="test"),
                    state,"apple","messages",read,END,True)
            with self.assertRaises(httpx.HTTPStatusError):
                a.collect(*args)
            self.assertEqual(state,{})
            a.collect(*args)
            a.collect(*args)
            self.assertEqual(starts,[None,None,END-timedelta(days=4)])
            self.assertEqual(calls,[500,1]*3)
            self.assertEqual(state["apple"]["newest"],START.isoformat())

    def test_google_contact_preview_and_replay(self):
        card = dict(first='Jo', last='Smith', phones=['021 000 1234'],
                    messaging=[['WeChat', 'jo123']])
        equivalent = dict(card, phones=['+64210001234'])
        self.assertEqual(mac_contacts.plan_cards([], [card, equivalent]), [card])
        self.assertEqual(mac_contacts.plan_cards([card], [equivalent]), [])
        for conflict in [dict(card, first='Other'), dict(card, phones=['+64211234567']),
                         dict(first='Jo', last='Smith', emails=['other@example.com'])]:
            with self.assertRaises(ValueError):
                mac_contacts.plan_cards([card], [conflict])
        with self.assertRaises(ValueError):
            mac_contacts.plan_cards([card, equivalent], [card])
        with self.assertRaises(ValueError):
            mac_contacts.plan_cards([], [dict(first='Jo', last='Smith')])

    def test_shared_number_cannot_choose_a_contact_by_input_order(self):
        a = dict(first='Jo', last='Smith', phones=['021 000 1234'])
        b = dict(first='Pat', last='Jones', phones=['+64210001234'])
        for cards in ([a, b], [b, a]):
            with self.assertRaisesRegex(ValueError, 'ContactNeedsReview'):
                mac_contacts.plan_cards([], cards)
            self.assertEqual(mac_contacts.sender_batch(cards), ([], 2))
        self.assertEqual(mac_contacts.sender_batch([a,a]), ([a],0))

    def test_sender_replay_uses_google_without_creating_a_second_card(self):
        from pqm_runtime import save_private
        target = self.root/'AddressBook.abcddb'
        db = sqlite3.connect(target)
        db.executescript("""
          create table ZABCDRECORD(ZFIRSTNAME,ZLASTNAME);
          create table ZABCDURLADDRESS(ZURL);
          create table ZABCDPHONENUMBER(ZFULLNUMBER);
          insert into ZABCDRECORD values('Alex','Smith');
        """)
        self.addCleanup(db.close)
        source = dict(account='personal@example.org',container='a')
        stamp = int(START.timestamp()*1000)
        save_private(self.root/'messenger-sync.json',dict(owner='10',
            chats={'1111111':dict(peer='Jo Smith'),'2222222':dict(peer='Alex Smith')},
            known={'a':['1111111',stamp,False,None],'b':['2222222',stamp,False,None],
                   'c':['3333333',stamp,True,None],'d':['4444444',stamp-1,False,None]}))
        (self.root/'facebook-owner').write_text('10')
        def write_batch(container, cards):
            self.assertEqual(container,'a')
            self.assertEqual(len(cards),1)
            self.assertEqual(cards[0]['first'],'Jo')
            db.execute("insert into ZABCDURLADDRESS values(?)",(cards[0]['urls'][0],))
            db.commit()
            return 1
        with patch.object(mac_contacts,'ROOT',self.root), patch('collector.START',START), \
                patch('local_imports.WHATSAPP',self.root/'absent'), \
                patch.object(mac_contacts,'google_book',return_value=target), \
                patch.object(mac_contacts,'save_senders',side_effect=write_batch) as save:
            for _ in range(2):
                mac_contacts.sync_senders(source,END)
            self.assertEqual(save.call_count,1)
            report = json.loads((self.root/'google-senders-status.json').read_text())
            self.assertEqual((report['review'],report['added']),(1,0))

    def test_whatsapp_requires_one_matching_name_and_phone(self):
        db = sqlite3.connect(self.root/'ContactsV2.sqlite')
        self.addCleanup(db.close)
        db.executescript("""
          create table ZWAADDRESSBOOKCONTACT(ZGIVENNAME,ZLASTNAME,ZPHONENUMBER,ZWHATSAPPID,ZLID);
          insert into ZWAADDRESSBOOKCONTACT values('Jo','Smith','0210001234','64210001234@s.whatsapp.net','77@lid');
        """)
        row = dict(person_id='77@lid',person='Jo Smith',is_group=False,from_me=False)
        with patch('local_imports.whatsapp',return_value=[row]):
            read = lambda: list(mac_contacts.whatsapp_senders(self.root/'chat.sqlite',START,END))
            self.assertEqual(len(read()),1)
            row['person']='Pat Smith'
            self.assertEqual(read(),[])
            row['person']='Jo Smith'
            db.execute("update ZWAADDRESSBOOKCONTACT set ZPHONENUMBER='0210001235'")
            db.commit()
            self.assertEqual(read(),[])

    def test_google_source_requires_enrolled_account_and_container(self):
        account = 'personal@example.org'
        path = self.root/'abc'/'AddressBook.abcddb'
        path.parent.mkdir()
        db = sqlite3.connect(path)
        db.executescript("""
            create table zabcdrecord(zexternalcollectionpath);
            insert into zabcdrecord values ('/accounts/personal%40example.org/cards/');
        """)
        db.close()
        self.assertEqual(mac_contacts.google_book([path], account, 'ABC:ABAccount'),path)
        with self.assertRaisesRegex(ValueError, 'GoogleAccountUnverified'):
            mac_contacts.google_book([path], 'other@example.org', 'abc')
        with self.assertRaisesRegex(ValueError, 'GoogleContainerUnavailable'):
            mac_contacts.google_book([path], account, 'other')

    def test_same_name_different_contact_ids(self):
        folder = self.root/"Application Support/AddressBook"
        folder.mkdir(parents=True)
        db = sqlite3.connect(folder/"AddressBook.abcddb")
        db.executescript("""
            create table ZABCDRECORD(Z_PK,ZUNIQUEID,ZFIRSTNAME,ZLASTNAME);
            create table ZABCDPHONENUMBER(ZOWNER,ZFULLNUMBER);
            create table ZABCDEMAILADDRESS(ZOWNER,ZADDRESS);
            insert into ZABCDRECORD values(1,'a','Jo','Smith'),(2,'b','Jo','Smith');
            insert into ZABCDPHONENUMBER values(1,'021 000 1234'),(2,'+64210001234');
            insert into ZABCDEMAILADDRESS values(2,'jo@example.com');
        """)
        db.close()
        with patch.object(mac_contacts,"LIB",self.root), patch.object(mac_contacts,"ROOT",self.root):
            self.assertEqual(mac_contacts.directory(),{"jo@example.com":("b","Jo Smith")})
