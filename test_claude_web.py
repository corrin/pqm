import unittest
from datetime import date, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import claude_web as web


class ClaudeReview(unittest.TestCase):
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
        self.assertNotIn('{{',prompt)
        self.assertNotIn('yesterday',prompt)
        self.assertNotIn('Downstream review',prompt)

    def test_replay_reads_receipt_without_resending(self):
        with TemporaryDirectory() as d, patch.object(web,'ROOT',Path(d)), patch.object(web,'run') as send, \
                patch.object(web,'Writer') as writer, patch.object(web,'receipt',return_value=0):
            Path(d,'claude-send-2026-12-20').write_text('1234')
            self.assertEqual(web.collect('2026-12-20'),0)
            send.assert_not_called()
            self.assertEqual(writer.return_value.send.call_args.args[-1][-2:], [0,None])
