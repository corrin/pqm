from datetime import date, datetime, UTC
from email.message import EmailMessage
from email.utils import format_datetime
from io import BytesIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch
from zipfile import ZipFile

import claude_export as export
import claude_web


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


class ExportTest(unittest.TestCase):
    def test_manifest_retry_and_duplicate_across_parts(self):
        with TemporaryDirectory() as d, patch.object(export,"neon_row") as upload, \
                patch.object(export,"browser_context") as browser, \
                patch.object(export,"request_download") as request, \
                patch.object(export,"save_download") as download:
            root = Path(d)
            folder = root/"claude-exports"
            folder.mkdir()
            path = folder/(DAY+".zip")
            path.write_text(json.dumps({"files":[LINK,LINK+"2",LINK+"3"]}))
            files = export.parts(path)
            files[0][0].write_bytes(archive_bytes())
            files[1][0].write_bytes(archive_bytes())
            download.side_effect = lambda page,url,p: p.write_bytes(archive_bytes("reply"))
            upload.return_value = dict(n=2)
            result = export.deliver(root,DAY,dict(CFG,automation_permitted=True),Mock())
            self.assertEqual(result,2)
            self.assertEqual(download.call_args.args[1],LINK+"3")
            self.assertEqual(download.call_count,1)
            request.assert_not_called()
            browser.return_value.close.assert_called_once()
            self.assertEqual(len(json.loads(upload.call_args.args[-1][1])),2)
            self.assertFalse(list(folder.glob("*.zip")))
            self.assertNotIn("secret",path.with_suffix(".done").read_text())

    def test_pending_request_resumes_without_second_click(self):
        with TemporaryDirectory() as d, patch.object(export,"mailbox") as mailbox, \
                patch.object(export,"request_export") as request, \
                patch.object(export,"wait_mail",return_value=LINK), \
                patch.object(export,"save_download") as save:
            pending = Path(d)/"request"
            pending.write_text(json.dumps(dict(account="acct",validity=123)))
            mailbox.return_value.__enter__.return_value.response.return_value=("UIDVALIDITY",[b"123"])
            export.request_download(Mock(),date.fromisoformat(DAY),CFG,pending,Path(d)/"archive")
            request.assert_not_called()
            save.assert_called_once()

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
        from playwright.sync_api import sync_playwright
        fields = "".join(f'<input role="spinbutton" aria-label="{key}, {bound}" '
                         'oninput="this.setAttribute(\'aria-valuenow\',Number(this.value))">'
                         for bound in ("From","To") for key in ("day","month","year"))
        html = f"""<label><input type="radio" onclick="dates.hidden=false">Custom</label>
        <div hidden id="dates">{fields}</div>
        <button onclick="send.hidden=false">Export</button>
        <button hidden id="send" onclick="otp.hidden=false">Send code</button>
        <input hidden id="otp" aria-label="Confirmation code">
        <button onclick="document.title=otp.value">Continue</button>"""
        def route(req):
            if req.request.url == LINK:
                req.fulfill(body=archive_bytes(),content_type="application/zip",
                            headers={"Content-Disposition":"attachment; filename=test.zip"})
            else:
                req.fulfill(body=html, content_type="text/html")
        with TemporaryDirectory() as d, sync_playwright() as pw:
            browser = export.browser_context(pw, Path(d))
            page = browser.pages[0]
            page.route("**/*",route)
            inbox = Mock()
            inbox.response.side_effect = [("UIDNEXT",[b"1"]),("UIDVALIDITY",[b"3"])]
            cfg = dict(CFG,sender="mail.anthropic.com",export_code_subject="Your Claude confirmation code")
            inbox.uid.side_effect = lambda cmd,*args: ("OK",[b"1"] if cmd=="SEARCH" else [
                (b"",mail("Enter this code to start a data export. 12345678",cfg["export_code_subject"],
                          "Anthropic <no-reply-test_123@mail.anthropic.com>"))])
            marker = Path(d)/"request"
            archive = Path(d)/"export.zip"
            export.request_export(page,date.fromisoformat(DAY),inbox,cfg,marker)
            self.assertEqual(page.title(),"12345678")
            self.assertEqual(json.loads(marker.read_text())["validity"],3)
            export.save_download(page,LINK,archive)
            self.assertEqual(export.read_chats(archive)[0]["uuid"],"chat")
            browser.close()
