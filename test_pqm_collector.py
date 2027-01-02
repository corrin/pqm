import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

import collector
import pqm_collector as service
from pqm_runtime import private_text, save_private


class FailureLog(unittest.TestCase):
    def test_says_where_without_the_message(self):
        from contextlib import redirect_stderr
        from io import StringIO
        from pqm_runtime import log_failure
        def reader(): raise PermissionError("private words")
        out = StringIO()
        with redirect_stderr(out):
            try:
                reader()
            except PermissionError as exc:
                self.assertEqual(log_failure("apple",exc),"PermissionError")
        self.assertRegex(out.getvalue(),r" apple PermissionError test_pqm_collector.py:\d+ < test_pqm_collector.py:\d+\n$")
        self.assertNotIn("private",out.getvalue())


    def test_extension_failure_names_the_script_line_only(self):
        from contextlib import redirect_stderr
        from io import StringIO
        from pqm_runtime import log_chrome_failure
        out = StringIO()
        stack = "TypeError: private words\n at request (chrome-extension://abc/worker.js:12:26)\n at sync (chrome-extension://abc/worker.js:101:18)"
        with redirect_stderr(out):
            log_chrome_failure("chatgpt-web",dict(reason="TypeError",stack=stack))
        self.assertRegex(out.getvalue(),r" chatgpt-web TypeError TypeError worker.js:12 < worker.js:101\n$")


    def test_output_without_a_console_reaches_a_log(self):
        with tempfile.TemporaryDirectory() as folder:
            script = Path(folder)/"sample.py"
            script.write_text("import sys\nsys.stdout = sys.stderr = None\nimport pqm_runtime\n"
                "try: 1/0\nexcept ZeroDivisionError as exc: pqm_runtime.log_failure('chrome',exc)\nraise KeyError('later')\n")
            data = Path(folder)/"data"
            env = dict(os.environ,PQM_DATA_DIR=str(data),PYTHONPATH=str(Path(service.__file__).parent))
            subprocess.run([sys.executable,str(script)],env=env,timeout=20)
            log = (data/"sample.log").read_text()
        self.assertIn("chrome ZeroDivisionError sample.py:4",log)
        self.assertIn("KeyError",log)


class RunNow(unittest.TestCase):
    def test_signal_repeats_finished_jobs_within_the_same_hour(self):
        started = []
        class Child:
            returncode = 0
            def __init__(self, command, **kw): started.append(command[-1])
            def poll(self): return 0
        naps = iter([None,service.run_now.set,None])
        def nap(_):
            step = next(naps,StopIteration)
            if step is StopIteration: raise KeyboardInterrupt
            if step: step()
        with tempfile.TemporaryDirectory() as folder, patch.object(service,"ROOT",Path(folder)), \
                patch.object(service,"MAC",True), patch.object(service,"keep_display_awake",return_value=None), \
                patch.object(service,"window",return_value=1), patch.object(service.subprocess,"Popen",Child), \
                patch.object(service.time,"sleep",nap), patch.object(service.mac_apps,"keychain_open",return_value=True), \
                patch.object(service.mac_apps,"keep_open") as apps, \
                patch.object(service.mac_apps,"fire_chrome_timers") as timers:
            with self.assertRaises(KeyboardInterrupt):
                service.supervise(("activity","imports","collector"),{})
        self.assertEqual(started,["activity","imports","collector"]*2)
        self.assertEqual(apps.call_count,2)
        timers.assert_called_once_with()

    def test_a_locked_screen_is_woken_until_it_clears(self):
        from unittest.mock import MagicMock
        with patch.object(service,"MAC",True), patch.object(service,"keep_display_awake",return_value=MagicMock()), \
                patch.object(service.mac_apps,"on_screen",return_value=True), patch.object(service.mac_apps,"keep_open"), \
                patch.object(service.mac_apps,"keychain_open",return_value=True), \
                patch.object(service.mac_apps,"screen_locked",side_effect=[True,True,False]), \
                patch.object(service.mac_apps,"wake") as wake, \
                patch.object(service.time,"sleep",side_effect=[None,None,KeyboardInterrupt]):
            with self.assertRaises(KeyboardInterrupt):
                service.supervise((),{})
        self.assertEqual(wake.call_count,2)

    def test_chrome_timers_use_each_extension_and_never_open_chrome(self):
        import mac_apps
        with patch.object(mac_apps,"running",return_value=False), patch.object(mac_apps.subprocess,"run") as run:
            mac_apps.fire_chrome_timers()
            run.assert_not_called()
        with patch.object(mac_apps,"running",return_value=True), patch.object(mac_apps.subprocess,"run") as run:
            mac_apps.fire_chrome_timers()
        pages = [call.args[0][-1] for call in run.call_args_list]
        self.assertEqual(len(set(pages)),3)
        self.assertTrue(all(p.startswith("chrome-extension://") and p.endswith("/run.html") for p in pages))


class CollectorRuntime(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.env = dict(os.environ, PQM_DATA_DIR=folder.name)
        self.script = str(Path(service.__file__).resolve())

    def test_monitor_does_not_sample_its_desktop(self):
        with patch.object(service,"ROOT",self.root), patch.object(service,"MAC",True):
            for options in ({},{"jobs":["foreground","collector"]}):
                save_private(self.root/"collector.json",dict(monitor_only=True,**options))
                self.assertNotIn("foreground",service.jobs())
                self.assertIn("collector",service.jobs())

    def test_linux_enrolment(self):
        with patch.object(service,"ROOT",self.root), patch.object(service,"MAC",False):
            self.assertEqual(service.jobs(),("collector",))
            (self.root/"discord.zip").touch()
            self.assertEqual(service.jobs(),("imports","collector"))
            for name in ("activity","display","unknown"):
                save_private(self.root/"collector.json",dict(jobs=[name]))
                with self.assertRaises(ValueError):
                    service.jobs()
            save_private(self.root/"collector.json",dict(jobs=["imports","collector"]))
            self.assertEqual(service.jobs(),("imports","collector"))

    def test_no_secondary_browser_or_keychain(self):
        root = Path(self.script).parent
        for source in root.glob("*.py"):
            if source.name.startswith("test_"):
                continue
            text = source.read_text(encoding="utf8")
            for forbidden in ("--user-data-dir","--profile-directory","--incognito",
                              "launch_persistent_context","SecItemCopyMatching","browser.cookies(",
                              "--remote-debugging","use-mock-keychain","password-store=basic"):
                self.assertNotIn(forbidden,text,msg=f"{source.name}: {forbidden}")
        for flag in ("--facebook-login","--strava-login","--authorize"):
            with patch.object(service,"ROOT",self.root),patch.object(sys,"argv",["collector",flag]):
                with self.assertRaises(SystemExit):
                    service.main()

    def test_chrome_path_and_child_command(self):
        with patch.object(collector,"MAC",False), patch.object(sys,"platform","linux"), \
                patch.dict(os.environ,XDG_CONFIG_HOME=str(self.root)):
            self.assertEqual(collector.chrome_root(),self.root/"google-chrome")
        self.assertEqual(service.child_command("collector"),
                         [sys.executable,self.script,"--job","collector"])
        with patch.object(sys,"frozen",True,create=True):
            self.assertEqual(service.child_command("collector"),[sys.executable,"--job","collector"])

    @unittest.skipUnless(os.name=="posix","POSIX collector service")
    def test_private_file_protection(self):
        path = self.root/"config.json"
        save_private(path,dict(key="fixture"))
        self.assertEqual(json.loads(private_text(path)),dict(key="fixture"))
        link = self.root/"link"
        link.symlink_to(path)
        with self.assertRaises(OSError):
            private_text(link)
        path.chmod(0o644)
        with self.assertRaises(PermissionError):
            private_text(path)

    @unittest.skipUnless(sys.platform.startswith("linux"),"Linux supervisor integration")
    def test_service_starts_two_real_children_and_releases_lock(self):
        import fcntl
        host = "ep-fixture.example.neon.tech"
        save_private(self.root/"profile.json",dict(neon_host=host))
        save_private(self.root/"config.json",dict(computer="fixture",
                     key=f"postgres://chat_writer@{host}/neondb"))
        save_private(self.root/"collector.json",dict(jobs=["imports","collector"],profiles={}))
        # A checkpointed export needs no database calls.
        archive = self.root/"discord.zip"
        archive.touch()
        (self.root/"discord-content.checked").write_text(str(archive.stat().st_mtime_ns))
        args = [sys.executable,self.script]
        def run(*options):
            return subprocess.run([*args,*options],cwd=self.root,env=self.env,check=True,
                                  capture_output=True,text=True,timeout=10)
        self.assertIn("imports collector",run("--job","check").stdout)
        with subprocess.Popen([*args,"--serve"],cwd=self.root,env=self.env,
                              stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True) as proc:
            try:
                deadline = time.monotonic()+12
                while not (self.root/"collector-id").exists() and proc.poll() is None and time.monotonic()<deadline:
                    time.sleep(.1)
                self.assertIsNone(proc.poll())
                self.assertTrue((self.root/"collector-id").exists())
                run("--serve")
                time.sleep(16)
            finally:
                proc.terminate()
                output = proc.communicate(timeout=15)[0]
        for name in ("imports","collector"):
            self.assertIn(name+" exit 0",output,(self.root/(name+".log")).read_text())
        self.assertFalse((self.root/"runs.log").exists())
        with (self.root/"service.lock").open("a") as lock:
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
