import subprocess
import sys
import tempfile
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import MagicMock, patch

import local_imports
import mac_apps


class MacApps(unittest.TestCase):
    def setUp(self):
        self.open = set()
        self.calls = []
        def run(command, **_):
            self.calls.append(command)
            if command[0] == "open":
                self.open.add(command[-1])
        patches = [patch.object(mac_apps.subprocess,"run",side_effect=run),
                   patch.object(mac_apps,"running",side_effect=lambda app: app in self.open),
                   patch.object(mac_apps.Path,"exists",return_value=True),
                   patch.object(mac_apps.time,"sleep")]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        self.appkit = MagicMock()
        self.app = MagicMock()
        self.appkit.NSRunningApplication.runningApplicationsWithBundleIdentifier_.return_value = [self.app]
        p = patch.dict(sys.modules, AppKit=self.appkit)
        p.start()
        self.addCleanup(p.stop)

    def test_opens_only_closed_apps(self):
        self.open.update(("Google Chrome","WeChat"))
        with patch.object(mac_apps,"on_screen",return_value=True):
            mac_apps.keep_open()
            mac_apps.keep_open()
        self.assertEqual(self.calls,[["open","-g","-a","BlueBubbles"]])

    def test_chrome_waits_for_the_keychain(self):
        self.open.update(("BlueBubbles","WeChat"))
        with patch.object(mac_apps,"on_screen",return_value=True), patch.object(mac_apps,"report_locked") as report, \
                patch.object(mac_apps,"keychain_open",side_effect=(False,True)):
            mac_apps.keep_open()
            self.assertEqual(self.calls,[])
            report.assert_called_once()
            mac_apps.keep_open()
        self.assertEqual(self.calls,[["open","-g","-a","Google Chrome"]])

    def test_opens_nothing_while_another_user_is_on_screen(self):
        with patch.object(mac_apps,"on_screen",return_value=False):
            mac_apps.keep_open()
            with mac_apps.whatsapp_synced():
                pass
        self.assertEqual(self.calls,[])
        self.app.terminate.assert_not_called()

    def test_quits_whatsapp_only_if_it_was_closed(self):
        with patch.object(mac_apps,"on_screen",return_value=True):
            with self.assertRaises(ValueError), mac_apps.whatsapp_synced():
                self.app.terminate.assert_not_called()
                raise ValueError
            self.app.terminate.assert_called_once()
            with mac_apps.whatsapp_synced():
                pass
        self.app.terminate.assert_called_once()
        self.assertEqual(len(self.calls),1)


class DailySync(unittest.TestCase):
    def test_first_import_of_the_day_opens_whatsapp(self):
        now = datetime.now(UTC)
        for previous,synced in ((None,1),(now-timedelta(days=1),1),(now,0)):
            with tempfile.TemporaryDirectory() as folder, \
                    patch.object(local_imports,"ROOT",Path(folder)), patch.object(local_imports,"MAC",True), \
                    patch.object(local_imports,"config"), patch.object(local_imports,"Writer"), \
                    patch.object(local_imports,"whatsapp",return_value=[]), \
                    patch.object(mac_apps,"whatsapp_synced") as sync:
                if previous:
                    (Path(folder)/"whatsapp-content.checked").write_text(previous.isoformat())
                local_imports.main()
                self.assertEqual(sync.call_count,synced)


if __name__ == "__main__":
    unittest.main()
