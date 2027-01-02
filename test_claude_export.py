from base64 import urlsafe_b64encode
from contextlib import nullcontext
from datetime import date, datetime, timedelta, UTC
from email.message import EmailMessage
from email.utils import format_datetime
from io import BytesIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch
from zipfile import ZipFile

import httpx

import claude_export as export
import claude_web
from claude_chrome import Browser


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


def inbox(messages, requests=None):
    """A Gmail API client over a mutable list of raw messages, oldest first."""
    def handle(request):
        if requests is not None:
            requests.append(request)
        mid = request.url.path.rsplit("/",1)[1]
        if mid == "messages":
            return httpx.Response(200,json=dict(messages=[dict(id=str(i)) for i in range(len(messages))][::-1])
                                  if messages else dict(resultSizeEstimate=0))
        return httpx.Response(200,json=dict(raw=urlsafe_b64encode(messages[int(mid)]).decode().rstrip("=")))
    return httpx.Client(transport=httpx.MockTransport(handle))


class ExportTest(unittest.TestCase):
    def test_automation_only_day_passes_with_no_turns(self):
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
                self.assertEqual(claude_web.collect(DAY),0)
                self.assertEqual(writer.return_value.send.call_args.args[-1][-2:],[0,None])
            upload.assert_not_called()

    def test_gmail_check_reads_no_messages(self):
        requests = []
        with patch.object(export,"mailbox",return_value=nullcontext(inbox([mail(LINK)],requests))) as mailbox, \
                patch("builtins.print") as output:
            self.assertEqual(export.gmail_check("example@gmail.com"),0)
            mailbox.assert_called_once_with(dict(mailbox="example@gmail.com"))
            request, = requests
            self.assertEqual((request.method,str(request.url.copy_with(query=None))),("GET",export.GMAIL))
            mailbox.side_effect = PermissionError("secret")
            self.assertEqual(export.gmail_check("example@gmail.com"),1)
            self.assertNotIn("secret",str(output.call_args_list))

    def test_gmail_confirmation_is_scoped_to_export(self):
        cfg = dict(CFG,sender=export.CLAUDE_MAIL,export_code_subject=export.EXPORT_SUBJECT)
        sender = "Anthropic <no-reply-test_123@mail.anthropic.com>"
        for body in ("Enter this code to sign in. 12345678","Change export settings. 12345678"):
            self.assertIsNone(export.mail_value(mail(body,export.EXPORT_SUBJECT,sender),cfg,0,"code"))
        with self.assertRaisesRegex(export.ExportError,"Ambiguous"):
            export.mail_value(mail("Start a data export. 12345678 87654321",
                                   export.EXPORT_SUBJECT,sender),cfg,0,"code")

    def test_manifest_retry_and_duplicate_across_parts(self):
        with TemporaryDirectory() as d, patch.object(export,"neon_row") as upload:
            browser = Mock()
            root = Path(d)
            folder = root/"claude-exports"
            folder.mkdir()
            path = folder/(DAY+".zip")
            path.write_text(json.dumps({"files":[LINK,LINK+"2",LINK+"3"]}))
            files = export.parts(path)
            files[0][0].write_bytes(archive_bytes())
            files[1][0].write_bytes(archive_bytes())
            browser.download.side_effect = lambda url,p: p.write_bytes(archive_bytes("reply"))
            upload.return_value = dict(n=2)
            result = export.deliver(root,DAY,dict(CFG,automation_permitted=True),Mock(),browser)
            self.assertEqual(result,(2,0))
            browser.download.assert_called_once_with(LINK+"3",files[2][0])
            browser.request.assert_not_called()
            self.assertEqual(len(json.loads(upload.call_args.args[-1][1])),2)
            self.assertFalse(list(folder.glob("*.zip")))
            self.assertNotIn("secret",path.with_suffix(".done").read_text())

    def test_pending_request_resumes_without_second_click(self):
        with TemporaryDirectory() as d, patch.object(export,"mailbox") as mailbox, \
                patch.object(export,"wait_mail",return_value=LINK):
            request = Mock()
            pending = Path(d)/"request"
            pending.write_text(json.dumps(dict(account="acct",since=0)))
            self.assertEqual(export.export_link(date.fromisoformat(DAY),CFG,pending,request),LINK)
            request.assert_not_called()
            with self.assertRaisesRegex(export.ExportError,"RequestMismatch"):
                export.export_link(date.fromisoformat(DAY),dict(CFG,account_uuid="other"),pending,None)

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
        since = int(datetime.now(UTC).timestamp())
        marker = dict(since=since)
        stale = mail(LINK+"old").replace(str(datetime.now(UTC).year).encode(),b"2020",1)
        requests = []
        messages = [stale]
        client = inbox(messages,requests)
        with self.assertRaisesRegex(export.ExportError,"Pending"):
            export.wait_mail(client,CFG,marker,"link",0)
        self.assertEqual(requests[0].url.params["q"],f"from:{CFG['sender']} after:{since-1}")
        messages.append(mail(LINK))
        self.assertEqual(export.wait_mail(client,CFG,marker,"link",0),LINK)
        messages.append(mail(LINK+"newer"))
        self.assertEqual(export.wait_mail(client,CFG,marker,"link",0),LINK+"newer")
        self.assertEqual({r.method for r in requests},{"GET"})

    def test_mail_failure_is_raised(self):
        client = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(403)))
        with self.assertRaises(httpx.HTTPStatusError):
            export.wait_mail(client,CFG,dict(since=0),"link",0)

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
                self.assertEqual(claude_web.collect(DAY),0)
                self.assertEqual(writer.return_value.send.call_args.args[-1][-2:],[1,None])
            done = path.with_suffix(".done")
            done.write_text(json.dumps(dict(json.loads(done.read_text()),issues=2)))
            self.assertEqual(claude_web.collect(DAY),1)
            self.assertEqual(writer.return_value.send.call_args.args[-1][-2:],[1,"ClaudePartial"])
            self.assertFalse(path.exists())
            self.assertEqual(upload.call_count,2)
            prompt.assert_not_called()
            fetch.assert_not_called()

    def test_controlled_download_and_email_challenge(self):
        with TemporaryDirectory() as d:
            cfg = dict(CFG,sender="mail.anthropic.com",export_code_subject="Your Claude confirmation code",
                       mailbox="test@gmail.com",automation_permitted=True)
            marker = Path(d)/"request"
            archive = Path(d)/"export.zip"
            download = Path(d)/"download.zip"
            download.write_bytes(archive_bytes())
            sender = "Anthropic <no-reply-test_123@mail.anthropic.com>"
            messages = [mail("Enter this code to start a data export. 12345678",export.EXPORT_SUBJECT,sender)]
            jobs = []

            def ask(job):
                jobs.append(job)
                if job["step"]!="download":
                    self.assertEqual(marker.exists(),job["step"]!="range")
                if job["step"]=="code":
                    messages.append(mail(LINK,export.READY,sender))
                return dict(ok=True,path=str(download),code=challenge)

            challenge = True
            day = date.fromisoformat(DAY)
            with patch.object(export,"mailbox",return_value=nullcontext(inbox(messages))):
                export.fetch(day,cfg,marker,archive,Browser(ask))
            self.assertEqual(jobs,[{"step":"range","from":DAY,"to":(day+timedelta(days=1)).isoformat()},
                                   dict(step="export"),dict(step="code",code="12345678"),
                                   dict(step="download",link=LINK)])
            self.assertFalse(marker.exists())
            self.assertEqual(export.read_chats(archive)[0]["uuid"],"chat")
            self.assertFalse(download.exists())
            challenge = False
            jobs.clear()
            messages[:] = [mail(LINK,export.READY,sender)]
            marker.unlink(missing_ok=True)
            archive.unlink()
            download.write_bytes(archive_bytes())
            with patch.object(export,"mailbox",return_value=nullcontext(inbox(messages))):
                export.fetch(day,cfg,marker,archive,Browser(ask))
            self.assertEqual([job["step"] for job in jobs],["range","export","download"])
            with self.assertRaisesRegex(export.ExportError,"ClaudeSignInRequired"):
                Browser(lambda job: dict(error="ClaudeSignInRequired")).step("range")
            with self.assertRaisesRegex(export.ExportError,"ClaudeBrowserFailed"):
                Browser(lambda job: dict(error="private page text")).step("range")
            with self.assertRaisesRegex(export.ExportError,"ClaudeDownloadOrigin"):
                Browser(ask).download("https://example.com/export",archive)
            download.write_text("not an archive")
            with self.assertRaises(ValueError):
                Browser(ask).download(LINK,Path(d)/"other.zip")
