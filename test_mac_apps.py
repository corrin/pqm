import unittest
from unittest.mock import patch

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
                   patch.object(mac_apps.Path,"exists",return_value=True)]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

    def test_opens_only_closed_apps(self):
        self.open.update(("Google Chrome","WeChat","WhatsApp"))
        with patch.object(mac_apps,"on_screen",return_value=True):
            mac_apps.keep_open()
            mac_apps.keep_open()
        self.assertEqual(self.calls,[["open","-g","-a","BlueBubbles"]])

    def test_chrome_waits_for_the_keychain(self):
        self.open.update(("BlueBubbles","WeChat","WhatsApp"))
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
        self.assertEqual(self.calls,[])


if __name__ == "__main__":
    unittest.main()
