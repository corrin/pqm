import unittest
import os
import time
from datetime import date, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import MagicMock, patch

import claude_web as web
import claude_mac as mac
import claude_export as export

URL = 'https://claude.ai/new'


class ClaudeReview(unittest.TestCase):
    def test_missing_profile_never_launches(self):
        with TemporaryDirectory() as d, patch.object(mac,'chrome_root',return_value=Path(d)), \
                patch.object(mac.subprocess,'run') as launch, \
                patch.dict('sys.modules',AppKit=MagicMock(),Quartz=MagicMock(),ApplicationServices=MagicMock(),wechat=MagicMock()):
            with self.assertRaisesRegex(export.ExportError,'ClaudeProfileUnavailable'):
                with mac.task_window(URL):
                    self.fail('missing profile')
            launch.assert_not_called()

    def test_only_new_window_closed_even_on_failure(self):
        ax, chrome, lock = MagicMock(), MagicMock(), MagicMock()
        area = dict(AXRole='AXWebArea',AXURL=URL)
        old, new = [dict(AXRole='AXWindow',AXCloseButton=name, AXChildren=[area,dict(AXSubrole='AXTabButton')])
                    for name in ('old','new')]
        windows = [old]
        ax.AXUIElementCreateApplication.return_value = dict(AXWindows=windows)
        ax.AXUIElementPerformAction.side_effect = lambda button, action: windows.remove(new)
        chrome.NSRunningApplication.runningApplicationWithProcessIdentifier_.return_value.bundleIdentifier.return_value = 'com.google.Chrome'
        quartz = MagicMock()
        quartz.CGSessionCopyCurrentDictionary.return_value = {}
        with patch.dict('sys.modules',AppKit=chrome, Quartz=quartz, ApplicationServices=ax,wechat=MagicMock(attr=dict.get)), \
                patch.object(mac,'chrome_root',return_value=lock), patch.object(mac.os,'readlink',return_value='mac-123'), \
                patch.object(mac.subprocess,'run',side_effect=lambda *a,**kw: windows.append(new)) as launch:
            with self.assertRaisesRegex(RuntimeError,'timeout'):
                with mac.task_window(URL) as (window,_):
                    self.assertIs(window,new)
                    raise RuntimeError('timeout')
            self.assertIn('--new-window',launch.call_args.args[0])
            self.assertFalse(any(arg.startswith(('--user-data-dir','--profile-directory')) for arg in launch.call_args.args[0]))
            self.assertEqual(windows,[old])
            ax.AXUIElementPerformAction.assert_called_once_with('new','AXPress')
            new['AXChildren'].append(dict(AXSubrole='AXTabButton'))
            with self.assertRaisesRegex(export.ExportError,'ClaudeWindowChanged'):
                mac.close_window(new,dict.get,ax.AXUIElementPerformAction)
            windows[:] = [dict(AXRole='AXApplication')]
            with self.assertRaisesRegex(export.ExportError,'ClaudeWindowsUnavailable'):
                with mac.task_window(URL):
                    self.fail('inaccessible windows')
            launch.assert_called_once()
            windows.clear()
            quartz.CGSessionCopyCurrentDictionary.return_value = {'CGSSessionScreenIsLocked':True}
            with self.assertRaisesRegex(export.ExportError,'ClaudeDesktopLocked'):
                with mac.task_window(URL):
                    self.fail('locked desktop')
            launch.assert_called_once()

    def test_timeout_before_page_ready_closes_only_matching_document(self):
        ax, chrome = MagicMock(), MagicMock()
        tab = dict(AXSubrole='AXTabButton')
        def window(name, url):
            return dict(AXRole='AXWindow',AXCloseButton=name,AXDocument=url,AXChildren=[tab])
        old = window('old',URL)
        other = window('other','https://example.org/')
        owned = window('owned',URL)
        windows = [old]
        ax.AXUIElementCreateApplication.return_value = dict(AXWindows=windows)
        ax.AXUIElementPerformAction.side_effect = lambda button,action: windows.remove(owned)
        chrome.NSRunningApplication.runningApplicationWithProcessIdentifier_.return_value.bundleIdentifier.return_value = 'com.google.Chrome'
        with patch.dict('sys.modules',AppKit=chrome,ApplicationServices=ax,wechat=MagicMock(attr=dict.get),
                        Quartz=MagicMock(CGSessionCopyCurrentDictionary=lambda:{})), \
                patch.object(mac,'chrome_root',return_value=MagicMock()), patch.object(mac.os,'readlink',return_value='mac-123'), \
                patch.object(mac.subprocess,'run',side_effect=lambda *a,**kw: windows.extend([other,owned])), \
                patch.object(mac.time,'monotonic',side_effect=[0,1,30,31,32]), patch.object(mac.time,'sleep'):
            with self.assertRaisesRegex(export.ExportError,'ClaudeControlUnavailable'):
                with mac.task_window(URL):
                    self.fail('page unavailable')
            self.assertEqual(windows,[old,other])
            ax.AXUIElementPerformAction.assert_called_once_with('owned','AXPress')

    def test_draft_check_cannot_submit(self):
        area = dict(AXRole='AXWebArea', AXURL='https://claude.ai/new', AXChildren=[
            dict(AXRole='AXTextArea', AXValue='PQM draft check 123'),
            dict(AXRole='AXButton', AXEnabled=True, AXDescription='Send')])
        with patch.dict('sys.modules',wechat=MagicMock(attr=dict.get)), \
                patch.object(web.time,'time_ns',return_value=123), \
                patch.object(mac,'task_window') as task, patch.object(mac,'press') as press:
            task.return_value.__enter__.return_value = (dict(AXChildren=[area]),area)
            self.assertEqual(web.run('2026-12-29',check_only=True),0)
            press.assert_not_called()
            task.return_value.__exit__.assert_called_once()
            area['AXURL']='https://claude.ai/login'
            with self.assertRaisesRegex(RuntimeError,'SignInRequired'):
                web.run('2026-12-29',check_only=True)

    def test_pending_mail_timeout_opens_no_window(self):
        with TemporaryDirectory() as d, \
                patch.object(export,"export_link",side_effect=export.ExportError("ClaudeExportPending")):
            browser = MagicMock()
            pending = Path(d)/"request"
            pending.touch()
            cfg = dict(automation_permitted=True, sender=export.CLAUDE_MAIL)
            with self.assertRaisesRegex(export.ExportError,"ClaudeExportPending"):
                export.fetch(date.today(),cfg,pending,Path(d)/"data.zip",browser)
            self.assertEqual(browser.mock_calls,[])

    def test_used_or_expired_links_request_a_new_export(self):
        with TemporaryDirectory() as d:
            archive = Path(d)/"2026-12-29.zip"
            pending = archive.with_suffix(".pending")
            cfg = dict(automation_permitted=True, sender=export.CLAUDE_MAIL)
            browser = MagicMock()
            browser.download.side_effect = export.ExportError("ClaudeLinkUsed")
            pending.touch()
            with patch.object(export,"export_link",return_value="link"), \
                    self.assertRaisesRegex(export.ExportError,"ClaudeLinkUsed"):
                export.fetch(date(2026,12,29),cfg,pending,archive,browser)
            self.assertFalse(pending.exists())
            pending.touch()
            os.utime(pending,(time.time()-web.REQUEST_SECONDS-1,)*2)
            def link(*args):
                self.assertFalse(pending.exists())
                raise export.ExportError("ClaudeExportPending")
            with patch.object(export,"export_link",side_effect=link), \
                    self.assertRaisesRegex(export.ExportError,"ClaudeExportPending"):
                export.fetch(date(2026,12,29),cfg,pending,archive,browser)

    def test_missed_days_catch_up_newest_first(self):
        with TemporaryDirectory() as d, patch.object(web,'ROOT',Path(d)):
            late = datetime.fromisoformat("2026-12-30T18:15+13:00")
            folder = Path(d)/"claude-exports"
            folder.mkdir()
            self.assertIsNone(web.due_day(late))
            (Path(d)/"claude-export.json").touch()
            self.assertIsNone(web.due_day(late.replace(hour=5,minute=11)))
            self.assertEqual(web.due_day(late),"2026-12-29")
            tried = folder/"2026-12-29.tried"
            tried.touch()
            os.utime(tried,(late.timestamp()-60,)*2)
            self.assertEqual(web.due_day(late),"2026-12-28")
            os.utime(tried,(late.timestamp()-3600,)*2)
            self.assertEqual(web.due_day(late),"2026-12-29")
            for day in range(23,30):
                (folder/f"2026-12-{day}.done").touch()
            self.assertIsNone(web.due_day(late))
            (folder/"2026-12-25.done").unlink()
            self.assertEqual(web.due_day(late),"2026-12-25")
            (Path(d)/"claude-send-2026-12-25").touch()
            self.assertIsNone(web.due_day(late))
            (folder/"2026-12-29.done").unlink()
            pending = folder/"2026-12-27.pending"
            pending.touch()
            os.utime(pending,(late.timestamp()-60,)*2)
            self.assertEqual(web.due_day(late),"2026-12-27")
            os.utime(pending,(late.timestamp()-web.REQUEST_SECONDS,)*2)
            self.assertEqual(web.due_day(late),"2026-12-29")

    def test_auckland_window(self):
        for utc, day in [('2026-12-22T16:11Z',None),('2026-12-22T16:12Z','2026-12-22'),
                         ('2026-12-22T16:45Z','2026-12-22'),('2026-12-22T16:55Z',None),
                         ('2026-06-11T17:20Z','2026-06-11')]:
            self.assertEqual(web.due_day(datetime.fromisoformat(utc)),day)

    def test_background_press_requires_one_matching_draft_and_button(self):
        editor = dict(AXRole='AXTextArea', AXValue='review yesterday')
        send = dict(AXRole='AXButton', AXDescription='Send message', AXEnabled=True)
        area = dict(AXChildren=[editor,send])
        self.assertIs(web.verified_send(area,'review yesterday',dict.get), send)
        self.assertIsNone(web.verified_send(area,'review today',dict.get))
        area['AXChildren'].append(send)
        self.assertIsNone(web.verified_send(area,'review yesterday',dict.get))

    def test_shared_prompt(self):
        prompt = web.review_prompt(Path('chat_review.md').read_text(encoding='utf8'),date(2026,12,20))
        self.assertIn("date '2026-12-20','claude'",prompt)
        self.assertIn("chat_tool='claude'",prompt)
        self.assertIn("(date '2026-12-20'+1)",prompt)
        self.assertNotIn('{{',prompt)
        self.assertNotIn('yesterday',prompt)
        self.assertNotIn('Downstream review',prompt)

    def test_replay_reads_receipt_without_resending(self):
        with TemporaryDirectory() as d, patch.object(web,'ROOT',Path(d)), patch.object(web,'run') as send, \
                patch.object(web,'Writer') as writer, patch.object(web,'receipt',return_value=(0,'complete')) as receipt:
            Path(d,'claude-send-2026-12-20').write_text('1234')
            self.assertEqual(web.collect('2026-12-20'),0)
            send.assert_not_called()
            self.assertEqual(writer.return_value.send.call_args.args[-1][-2:], [0,None])
            for n in (0,3):
                receipt.return_value = (n,'partial')
                self.assertEqual(web.collect('2026-12-20'),1)
                self.assertEqual(writer.return_value.send.call_args.args[-1][-2:], [n,'ClaudePartial'])
            send.assert_not_called()
