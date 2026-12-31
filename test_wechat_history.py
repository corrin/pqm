import unittest

from wechat_history import compare, report


class History(unittest.TestCase):
    def test_multiline_and_repeated_messages(self):
        titles = ["one\ntwo", "ok", "ok"]
        history = ["ok 2026-12-29 19:58"] * 2 + ["one\ntwo 2026-12-29 19:03"]
        labels = ["A", "B", "B"]
        self.assertEqual(report(titles, history, labels, labels),
                         dict(rows=3, distinct_labels=2, distinct_minutes=2,
                              repeated_rows=1, latest_minute="2026-12-29T19:58"))
        with self.assertRaisesRegex(ValueError, "SenderUnverified"):
            report(titles, history, labels, ["A", "B", "A"])

    def test_rejects_missing_changed_and_reversed_rows(self):
        for history in ([], ["other 2026-1-1 09:00", "a 2026-1-1 08:00"],
                        ["b 2026-1-1 08:00", "a 2026-1-1 09:00"]):
            with self.assertRaises(ValueError):
                compare(["a", "b"], history)
