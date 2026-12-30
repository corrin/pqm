from datetime import date, datetime, UTC
from email.message import EmailMessage
from email.utils import format_datetime
from io import BytesIO
import imaplib
import os
import json
from pathlib import Path
from socketserver import StreamRequestHandler, TCPServer
from tempfile import TemporaryDirectory
from threading import Thread
import unittest
from unittest.mock import Mock, patch
from zipfile import ZipFile

import claude_export as export
import claude_web
import claude_mac as mac


CFG = dict(account_uuid="acct", sender="test@anthropic.com",
           export_code_subject="Verify your Claude export")
LINK = "https://claude.ai/download/export?token=secret"
DAY = "2026-12-28"


def mail(body, subject=export.READY, sender=CFG["sender"]):
    msg = EmailMessage()
    msg["From"] = sender
    msg["Date"] = format_datetime(datetime.now(UTC))
    msg["Subject"] = subject
    msg.set_content(body)
    return msg.as_bytes()


def archive_bytes(mid="msg"):
    buf = BytesIO()
    with ZipFile(buf, "w") as z:
        z.writestr("conversations.json", json.dumps([dict(uuid="chat",account=dict(uuid="acct"),
            chat_messages=[dict(uuid=mid,created_at="2026-12-28T05:00:00Z",
                                sender="human",text="test")])]))
    return buf.getvalue()


class ExportInbox(StreamRequestHandler):
    def handle(self):
        self.wfile.write(b"* OK test inbox\r\n")
        searches = 0
        for line in self.rfile:
            tag, command = line.rstrip().split(b" ",1)
            if command == b"CAPABILITY":
                self.wfile.write(b"* CAPABILITY IMAP4rev1\r\n")
            elif command == b"EXAMINE INBOX":
                self.wfile.write(b"* 0 EXISTS\r\n* OK [UIDNEXT 1] next\r\n* OK [UIDVALIDITY 3] valid\r\n")
            elif command == b'UID SEARCH UID 1:* FROM "mail.anthropic.com"':
                searches += 1
                self.wfile.write(b"* SEARCH 1\r\n" if searches == 1 else b"* SEARCH 1 2\r\n")
            elif command in (b"UID FETCH 1 (BODY.PEEK[])", b"UID FETCH 2 (BODY.PEEK[])"):
                uid = command.split()[2]
                subject, body = ((export.EXPORT_SUBJECT,"Enter this code to start a data export. 12345678")
                                 if uid == b"1" else (export.READY, LINK))
                raw = mail(body,subject,"Anthropic <no-reply-test_123@mail.anthropic.com>")
                self.wfile.write(b"* %s FETCH (UID %s BODY[] {%d}\r\n" % (uid,uid,len(raw))
                                 + raw + b")\r\n")
            elif command == b"LOGOUT":
                self.wfile.write(b"* BYE closing\r\n")
                return
            elif command != b"NOOP" and not command.startswith(b"LOGIN "):
                self.wfile.write(tag+b" BAD unexpected command\r\n")
                continue
            self.wfile.write(tag+b" OK done\r\n")


class ExportTest(unittest.TestCase):
    def test_automation_only_is_not_a_verified_empty_day(self):
        with TemporaryDirectory() as d, patch.object(export,"neon_row") as upload, \
                patch.object(claude_web,"ROOT",Path(d)), patch.object(claude_web,"Writer") as writer:
            root = Path(d)
            (root/"claude-export.json").write_text(json.dumps(CFG))
            folder = root/"claude-exports"
            folder.mkdir(mode=0o700)
            chats = [dict(uuid="chat",account=dict(uuid="acct"),chat_messages=[dict(
                uuid="auto",sender="human",created_at=DAY+"T01:00:00Z",
                content=[dict(type="injected_prompt_block",injection_source="client_hidden_context",
                              prompt="scheduled task")])])]
            with ZipFile(folder/(DAY+".zip"),"w") as archive:
                archive.writestr("conversations.json",json.dumps(chats))
            for _ in range(2):
                self.assertEqual(claude_web.collect(DAY),1)
                self.assertEqual(writer.return_value.send.call_args.args[-1][-2:],[0,"ClaudeAutomationOnly"])
            upload.assert_not_called()

    def test_setup_verifies_before_replacing_and_binds_credentials(self):
        cfg = dict(mailbox="test@gmail.com", imap_host="imap.gmail.com")
        with TemporaryDirectory() as d, patch.object(export,"ROOT",Path(d)), \
                patch.object(export,"getpass",return_value="test only"), \
                patch.object(export,"connect_imap") as connect, patch("builtins.print") as output:
            client = connect.return_value
            client.__enter__.return_value = client
            client.select.return_value = ("OK", [])
            client.response.side_effect = [("UIDNEXT",[b"10"]),("UIDVALIDITY",[b"1"])]
            client.uid.return_value = ("OK",[b"9"])
            self.assertEqual(export.gmail_check(cfg["mailbox"],setup=True),0)
            self.assertEqual(export.mail_password(cfg),"testonly")
            for other in (dict(cfg,mailbox="other"),dict(cfg,imap_host="example.org")):
                with self.assertRaisesRegex(export.ExportError,"AccountMismatch"):
                    export.mail_password(other)
            client.login.side_effect = imaplib.IMAP4.error("mail failed")
            with patch.object(export,"getpass",return_value="rejected"):
                self.assertEqual(export.gmail_check(cfg["mailbox"],setup=True),1)
            self.assertEqual(export.mail_password(cfg),"testonly")
            self.assertNotIn("testonly",str(output.call_args_list))
            self.assertNotIn("rejected",str(output.call_args_list))
            if os.name=="posix":
                path = Path(d)/"claude-mail.json"
                self.assertEqual(path.stat().st_mode & 0o777,0o600)
                path.chmod(0o644)
                with self.assertRaisesRegex(export.ExportError,"CredentialUnavailable"):
                    export.mail_password(cfg)

    def test_gmail_check_reads_no_messages(self):
        with patch.object(export,"connect_imap") as connect, \
                patch.object(export,"mail_password",return_value="fixture"), \
                patch("builtins.print") as output:
            mail_client = connect.return_value
            mail_client.__enter__.return_value = mail_client
            mail_client.select.return_value = ("OK", [])
            mail_client.response.side_effect = [("UIDNEXT",[b"10"]),("UIDVALIDITY",[b"1"])]
            mail_client.uid.return_value = ("OK",[b"9"])
            self.assertEqual(export.gmail_check("example@gmail.com"),0)
            connect.assert_called_once_with("imap.gmail.com")
            mail_client.select.assert_called_once_with("INBOX",readonly=True)
            mail_client.uid.assert_called_once_with("SEARCH",None,"UID","10:*","FROM",'"mail.anthropic.com"')
            self.assertNotIn("fixture",str(output.call_args_list))
            with self.assertRaisesRegex(export.ExportError,"GmailHost"):
                export.mailbox(dict(mailbox="example@gmail.com",imap_host="example.org"))
            connect.assert_called_once()

    def test_gmail_confirmation_is_scoped_to_export(self):
        cfg = dict(CFG,sender=export.CLAUDE_MAIL,export_code_subject=export.EXPORT_SUBJECT)
        sender = "Anthropic <no-reply-test_123@mail.anthropic.com>"
        for body in ("Enter this code to sign in. 12345678","Change export settings. 12345678"):
            self.assertIsNone(export.mail_value(mail(body,export.EXPORT_SUBJECT,sender),cfg,0,"code"))
        with self.assertRaisesRegex(export.ExportError,"Ambiguous"):
            export.mail_value(mail("Start a data export. 12345678 87654321",
                                   export.EXPORT_SUBJECT,sender),cfg,0,"code")

    @patch.object(export, "MAC", True)
    def test_manifest_retry_and_duplicate_across_parts(self):
        with TemporaryDirectory() as d, patch.object(export,"neon_row") as upload, \
                patch.object(mac,"task_window") as browser, \
                patch.object(mac,"request") as request, \
                patch.object(mac,"save_download") as download:
            root = Path(d)
            folder = root/"claude-exports"
            folder.mkdir()
            path = folder/(DAY+".zip")
            path.write_text(json.dumps({"files":[LINK,LINK+"2",LINK+"3"]}))
            files = export.parts(path)
            files[0][0].write_bytes(archive_bytes())
            files[1][0].write_bytes(archive_bytes())
            browser.return_value.__enter__.return_value = (Mock(),Mock())
            download.side_effect = lambda page,url,p: p.write_bytes(archive_bytes("reply"))
            upload.return_value = dict(n=2)
            result = export.deliver(root,DAY,dict(CFG,automation_permitted=True),Mock())
            self.assertEqual(result,2)
            self.assertEqual(download.call_args.args[1],LINK+"3")
            self.assertEqual(download.call_count,1)
            request.assert_not_called()
            browser.return_value.__exit__.assert_called_once()
            self.assertEqual(len(json.loads(upload.call_args.args[-1][1])),2)
            self.assertFalse(list(folder.glob("*.zip")))
            self.assertNotIn("secret",path.with_suffix(".done").read_text())

    def test_pending_request_resumes_without_second_click(self):
        with TemporaryDirectory() as d, patch.object(export,"mailbox") as mailbox, \
                patch.object(mac,"request") as request, \
                patch.object(export,"wait_mail",return_value=LINK), \
                patch.object(mac,"save_download") as save:
            pending = Path(d)/"request"
            pending.write_text(json.dumps(dict(account="acct",validity=123)))
            mailbox.return_value.__enter__.return_value.response.return_value=("UIDVALIDITY",[b"123"])
            self.assertEqual(export.export_link(None,date.fromisoformat(DAY),CFG,pending,None),LINK)
            request.assert_not_called()
            save.assert_not_called()

    def test_account_manifest_only_downloads_conversations(self):
        with TemporaryDirectory() as d:
            path = Path(d)/"day.zip"
            files = [dict(category=kind,part=part,export_url=LINK+str(i))
                     for i,(kind,part) in enumerate([("light_metadata",0),("projects",0),
                                                     ("conversations",0),("conversations",1)])]
            path.write_text(json.dumps(dict(total_files=4,data_files=files)))
            self.assertEqual([url for _,url in export.parts(path)],[LINK+"2",LINK+"3"])
            files.pop(2)
            path.write_text(json.dumps(dict(total_files=3,data_files=files)))
            with self.assertRaisesRegex(export.ExportError,"InvalidManifest"):
                export.parts(path)

    def test_rejected_manifest_and_wrong_account_never_upload(self):
        with TemporaryDirectory() as d, patch.object(export,"neon_row") as upload:
            root = Path(d)
            folder = root/"claude-exports"
            folder.mkdir()
            path = folder/(DAY+".zip")
            path.write_text(json.dumps([LINK,"https://example.com/download"]))
            with self.assertRaisesRegex(export.ExportError,"Origin"):
                export.deliver(root,DAY,CFG,Mock())
            path.write_bytes(archive_bytes())
            with self.assertRaises(PermissionError):
                export.deliver(root,DAY,dict(CFG,account_uuid="other"),Mock())
            upload.assert_not_called()

    def test_mail_scope(self):
        self.assertEqual(export.mail_value(mail(LINK),CFG,0,"link"),LINK)
        self.assertIsNone(export.mail_value(mail(LINK),CFG,0,"code"))
        self.assertIsNone(export.mail_value(mail(LINK),CFG,10**12,"link"))
        self.assertIsNone(export.mail_value(mail(LINK,sender="test@notanthropic.com"),CFG,0,"link"))
        for link in (LINK.replace("claude.ai","claude.ai.evil"),LINK+" "+LINK+"2"):
            with self.assertRaises(export.ExportError):
                export.mail_value(mail(link),CFG,0,"link")
        code = mail("Code 123456",CFG["export_code_subject"])
        self.assertEqual(export.mail_value(code,CFG,0,"code"),"123456")
        self.assertIsNone(export.mail_value(code,dict(sender=CFG["sender"]),0,"code"))

    def test_retry_waits_for_fresh_mail(self):
        inbox = Mock()
        marker = dict(since=0,next=10)
        inbox.uid.return_value = ("OK",[b"9"])
        with self.assertRaisesRegex(export.ExportError,"Pending"):
            export.wait_mail(inbox,CFG,marker,"link",0)
        inbox.uid.assert_called_once()
        inbox.uid.side_effect = [("OK",[b"10"]),("OK",[(b"",mail(LINK))])]
        self.assertEqual(export.wait_mail(inbox,CFG,marker,"link",0),LINK)
        self.assertEqual(inbox.uid.call_args.args[-1],"(BODY.PEEK[])")

    def test_upload_retry_and_replay(self):
        with TemporaryDirectory() as d, patch.object(export,"fetch") as fetch, \
                patch.object(export,"neon_row",side_effect=[TimeoutError,dict(n=1)]) as upload, \
                patch.object(claude_web,"ROOT",Path(d)), patch.object(claude_web,"Writer") as writer, \
                patch.object(claude_web,"run") as prompt:
            root = Path(d)
            (root/"claude-export.json").write_text(json.dumps(CFG))
            folder = root/"claude-exports"
            folder.mkdir()
            path = folder/(DAY+".zip")
            path.write_bytes(archive_bytes())
            self.assertEqual(claude_web.collect(DAY),1)
            self.assertTrue(path.exists())
            for _ in range(2):
                self.assertEqual(claude_web.collect(DAY),1)
                self.assertEqual(writer.return_value.send.call_args.args[-1][-2:],[1,"ClaudePartial"])
            self.assertFalse(path.exists())
            self.assertEqual(upload.call_count,2)
            prompt.assert_not_called()
            fetch.assert_not_called()

    def test_controlled_download_and_email_challenge(self):
        with TemporaryDirectory() as d, patch.object(export,"MAC",True), patch.object(mac,"task_window") as task, \
                patch.object(mac,"set_range"), patch.object(mac,"control",return_value=Mock()), \
                patch.object(mac,"press"), patch.object(mac,"type_digits") as digits, \
                patch.object(mac,"save_download") as save:
            window = Mock()
            task.return_value.__enter__.return_value = (window,None)
            save.side_effect = lambda w,url,path: path.write_bytes(archive_bytes())
            cfg = dict(CFG,sender="mail.anthropic.com",export_code_subject="Your Claude confirmation code",
                       mailbox="test@gmail.com", imap_host="imap.gmail.com")
            marker = Path(d)/"request"
            archive = Path(d)/"export.zip"
            export.save_private(Path(d)/"claude-mail.json", dict(cfg,password="fixture"))
            with TCPServer(("127.0.0.1",0), ExportInbox) as server, \
                    patch.object(export,"ROOT",Path(d)), \
                    patch.object(export,"connect_imap",side_effect=lambda host:
                                 imaplib.IMAP4(*server.server_address,timeout=10)):
                Thread(target=server.handle_request,daemon=True).start()
                export.fetch(Path(d),date.fromisoformat(DAY),dict(cfg,automation_permitted=True),marker,archive)
            self.assertEqual(digits.call_args.args[-1],"12345678")
            save.assert_called_once_with(window,LINK,archive)
            self.assertEqual(json.loads(marker.read_text())["validity"],3)
            self.assertEqual(export.read_chats(archive)[0]["uuid"],"chat")
            task.return_value.__exit__.assert_called_once()
