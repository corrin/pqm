import unittest
from datetime import date, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import MagicMock, patch

import claude_web as web


class ClaudeReview(unittest.TestCase):
    def test_cleanup_only_single_tab_test_windows(self):
        press = MagicMock(return_value=0)
        editor = dict(AXRole='AXTextArea', AXValue='PQM draft check 123')
        area = dict(AXRole='AXWebArea', AXURL='https://claude.ai/new', AXChildren=[
            editor, dict(AXRole='AXButton', AXEnabled=True, AXDescription='Send')])
        group = dict(AXRole='AXTabGroup', AXTabs=[{},{}])
        window = dict(AXChildren=[area,group], AXCloseButton='close')
        app = dict(AXWindows=[window])
        web.close_test_drafts(app, dict.get, press)
        group['AXTabs'] = [{}]
        editor['AXValue'] += ' my edits'
        web.close_test_drafts(app, dict.get, press)
        press.assert_not_called()
        editor['AXValue'] = 'PQM draft check 123'
        web.close_test_drafts(app, dict.get, press)
        press.assert_called_once_with('close','AXPress')
        press.reset_mock()
        control = dict(AXRole='AXButton',AXDescription='Close tab')
        del group['AXTabs']
        group['AXChildren'] = [{},dict(AXSubrole='AXTabButton', AXSelected=True, AXChildren=[control])]
        web.close_test_drafts(app, dict.get, press)
        press.assert_called_once_with(control,'AXPress')

    def test_draft_check_cannot_submit(self):
        ax, quartz, chrome = MagicMock(), MagicMock(), MagicMock()
        area = dict(AXRole='AXWebArea', AXURL='https://claude.ai/new', AXChildren=[
            dict(AXRole='AXTextArea', AXValue='PQM draft check 123'),
            dict(AXRole='AXButton', AXEnabled=True, AXDescription='Send')])
        old = dict(AXRole='AXWebArea', AXURL='https://claude.ai/new', AXChildren=[
            dict(AXRole='AXTextArea', AXValue='PQM draft check 122'),area['AXChildren'][1]])
        ax.AXUIElementCreateApplication.return_value = {'AXMainWindow':old, 'AXWindows':[old,area]}
        chrome.NSRunningApplication.runningApplicationWithProcessIdentifier_.return_value.bundleIdentifier.return_value = 'com.google.Chrome'
        with TemporaryDirectory() as d, patch.object(web,'ROOT',Path(d)), \
                patch.dict('sys.modules',AppKit=chrome, ApplicationServices=ax, Quartz=quartz,
                           wechat=MagicMock(attr=dict.get)), patch.object(web.time,'sleep'), \
                patch.object(web.time,'time_ns',return_value=123), \
                patch.object(web.os,'readlink',return_value='mac-123'), patch.object(web.subprocess,'run') as launch:
            self.assertEqual(web.run('2026-12-29',check_only=True),0)
            self.assertIn('--no-first-run',launch.call_args.args[0])
            self.assertNotIn('--new-window',launch.call_args.args[0])
            self.assertFalse(list(Path(d).iterdir()))
            ax.AXUIElementPerformAction.assert_not_called()
            quartz.CGEventPostToPid.assert_not_called()
            area['AXURL']='https://claude.ai.example.com/new'
            with self.assertRaisesRegex(RuntimeError,'DraftUnavailable'):
                web.run('2026-12-29',check_only=True)

    def test_background_window_without_focus(self):
        area = dict(AXRole='AXWebArea', AXURL='https://claude.ai/chat/uuid')
        window = dict(AXRole='AXWindow',AXChildren=[area])
        self.assertEqual(list(web.claude_pages({'AXWindows':[window]}, dict.get)),
                         [(window,area,'chat')])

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
