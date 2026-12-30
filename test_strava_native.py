import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

from strava_native import handle


class Native(unittest.TestCase):
    def test_bind_and_replay(self):
        with tempfile.TemporaryDirectory() as d:
            owner = Path(d)/'athlete'
            w = Mock()
            def submit(**data):
                return handle(dict(athlete='123',**data),w,owner)
            self.assertFalse(submit(kind='check')['ok'])
            self.assertTrue(submit(kind='check',enrol=True)['ok'])
            self.assertFalse(handle(dict(kind='check',athlete='999',enrol=True),w,owner)['ok'])
            w.scan.assert_not_called()
            row = dict(id=6,sport_type='Run',start_time='2026-12-15T09:00:00+0000',
                       elapsed_time_raw=35,description='private')
            result = submit(kind='batch',until='2026-12-16T01:00:00Z',rows=[row])
            self.assertEqual(result,dict(ok=True,count=1))
            self.assertEqual(list(w.scan.call_args.args[3]),
                [['6','2026-12-15T09:00:00+00:00','2026-12-15T09:00:35+00:00','Run']])

    def test_error_allowlist(self):
        w = Mock()
        with self.assertRaises(ValueError):
            handle(dict(kind='error',reason='private',until='2026-12-16T01:00:00Z'),w)
        w.send.assert_not_called()
