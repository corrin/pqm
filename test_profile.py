import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from pqm_profile import ROOT, load, render


class ProfileTest(unittest.TestCase):
    def test_without_profile(self):
        with TemporaryDirectory() as tmp:
            self.assertEqual(load(Path(tmp) / "missing.json"), {})

    def test_render_example(self):
        profile = load(ROOT / "profile.example.json")
        files = render(profile)
        self.assertIn("'" + profile["neon_host"] + "'", files["chatlog.sql"])
        self.assertIn("'example-day_job'", files["live.sql"])
        self.assertIn("'task:' || 'example-friends'", files["reconcile.sql"])
        self.assertIn("shared@example.org", files["morning.md"])
        for name, body in files.items():
            self.assertNotIn("@@", body, name)
            if name.endswith(".sql"):
                self.assertNotIn("{{", body, name)

    def test_reject_invalid_host_or_id(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "profile.json"
            path.write_text('{"neon_host": "ep-test.example.neon.tech.invalid"}')
            with self.assertRaises(ValueError):
                load(path)
        profile = load(ROOT / "profile.example.json")
        profile["todoist"]["exercise"] = "bad'id"
        with self.assertRaises(ValueError):
            render(profile)
