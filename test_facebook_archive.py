import hashlib
import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from facebook_archive import compare


class ArchiveCheck(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)/'archive.zip'
        self.msg = dict(senderName='Example', timestamp=1798650000123,
                        text='private message', messageId='123')
        self.ref = dict(sec='1798650000', message_id='123', n=15,
                        h=hashlib.sha256(b'private message').hexdigest())

    def run_check(self, messages):
        with ZipFile(self.path, 'w') as z:
            z.writestr('messages/sample.json', json.dumps(dict(threadName='Test', messages=messages,
                                                               participants=['Example'])))
            z.writestr('media/ignore.bin', b'ignore')
        return compare(self.path, [self.ref])

    def test_counts_without_text(self):
        result = self.run_check([self.msg])
        self.assertEqual(result['id_and_second'], 1)
        self.assertEqual(result['unique_text_and_second'], 1)
        self.assertNotIn('private message', str(result))
        self.assertEqual(list(self.path.parent.iterdir()), [self.path])

    def test_report_reconciles_written_rows_and_skips(self):
        self.run_check([self.msg])
        report = dict(threads=dict(exported=1, failed=0),
                      messages=dict(written=1, decodeFailures=0, excludedDisappearingAndRaven=0,
                                    skippedByReason=dict(admin_message=1)))
        with ZipFile(self.path, 'a') as z:
            z.writestr('export_report.json', json.dumps(report))
        result = compare(self.path, [self.ref, dict(self.ref, message_id='other', n=0, h=None)])
        self.assertEqual(result['id_second_and_text'], 1)
        self.assertEqual(result['missing_without_text'], 1)
        self.assertEqual(result['skipped'], 1)
        with ZipFile(self.path,'a') as z:
            z.writestr('messages/extra.json', json.dumps(dict(threadName='Extra', participants=[], messages=[])))
        with self.assertRaisesRegex(ValueError, 'ReportCountMismatch'):
            compare(self.path, [self.ref])

    def test_repeated_body_is_ambiguous(self):
        result = self.run_check([self.msg, dict(self.msg, messageId='456')])
        self.assertEqual(result['ambiguous_text'], 1)
        self.assertNotIn('unique_text_and_second', result)

    def test_unsent_and_invalid_times_are_not_matches(self):
        result = self.run_check([dict(self.msg, isUnsent=True),dict(self.msg,timestamp=1)])
        self.assertEqual(result['invalid_time'], 1)
        self.assertEqual(result['no_exact_text_match'], 1)

    def test_wrong_archive_is_not_a_quiet_day(self):
        with ZipFile(self.path, 'w') as z:
            z.writestr('metadata.json', '{}')
        with self.assertRaisesRegex(ValueError, 'NoSecureThreads'):
            compare(self.path, [self.ref])

    def test_classic_meta_format_is_not_secure_storage(self):
        with ZipFile(self.path, 'w') as z:
            z.writestr('message_1.json', '{"title":"Test","participants":[],"messages":[]}')
        with self.assertRaisesRegex(ValueError, 'UnexpectedThread'):
            compare(self.path, [self.ref])
