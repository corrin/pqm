from datetime import date
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile

from claude_export_probe import inspect_day, read_chats, review_items


def turn(mid, at, sender="human"):
    return dict(uuid=mid, created_at=at, sender=sender, text="private")


class ClaudeExportProbe(unittest.TestCase):
    def test_enrolled_account_order_and_redaction(self):
        at = "2026-12-28T02:00:00Z"
        secret = dict(turn("b", at), text="password: sensitive")
        blocks = dict(turn("a", "2026-12-27T23:00:00Z"), truncated=True, content=[
            dict(type="text", text="one"), dict(type="tool_result", text="sensitive"),
            dict(type="text", text="two")])
        chats = [dict(uuid="old", account=dict(uuid="acct"), name="password: sensitive",
                      chat_messages=[secret, blocks, blocks, turn("c", at, "assistant")])]
        day = date(2026, 12, 28)
        for account in ("", None, "other"):
            with self.assertRaises(PermissionError):
                review_items(chats, day, account)
        summary, items = review_items(chats, day, "acct")
        self.assertEqual(summary["archive_issues"], 2)
        self.assertEqual([i["message_id"] for i in items], ["a","b"])
        self.assertEqual(items[0]["body"], "one\ntwo")
        self.assertEqual(items[0]["basis"], "excerpt")
        self.assertEqual(items[1]["withheld"], "possible_credential")
        self.assertNotIn("sensitive", json.dumps(items))

    def test_zip_revisited_chat_and_midnight(self):
        first = turn("a", "2026-12-27T11:00:00Z")
        chats = [dict(uuid="old", created_at="2024-01-01T00:00:00Z",
                      updated_at="2026-12-30T01:00:00Z", chat_messages=[
                          first, first, turn("b", "2026-12-28T10:59:59Z"),
                          turn("c", "2026-12-28T11:00:00Z"),
                          turn("d", "2026-12-28T08:00:00Z", "assistant")])]
        with TemporaryDirectory() as folder:
            path = Path(folder) / "data.zip"
            with ZipFile(path, "w") as archive:
                archive.writestr("export/conversations.json", json.dumps(chats))
            result = inspect_day(read_chats(path), date(2026, 12, 28), ["old", "other"])
        self.assertEqual(result["candidate_turns"], 2)
        self.assertEqual(result["archive_duplicates"], 1)
        self.assertEqual(result["expected_chats_without_turns"], 1)
        self.assertNotIn("private", json.dumps(result))

    def test_short_dst_day_and_invalid_records(self):
        messages = [turn("a", "2026-09-26T12:00:00Z"), turn("b", "2026-09-27T11:00:00Z"),
                    turn("c", "2026-09-27T08:00:00"), turn("d", None), {}]
        result = inspect_day([dict(uuid="x", chat_messages=messages), {}], date(2026, 9, 27))
        self.assertEqual(result["candidate_turns"], 1)
        self.assertEqual(result["archive_issues"], 4)
        self.assertEqual(result["coverage"], "unverified")

    def test_ambiguous_archive(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "data.zip"
            with ZipFile(path, "w") as archive:
                for name in ("one", "two"):
                    archive.writestr(name + "/conversations.json", "[]")
            with self.assertRaises(ValueError):
                read_chats(path)
