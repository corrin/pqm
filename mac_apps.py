"""Open the Mac apps that collection relies on."""
from contextlib import contextmanager
import os
from pathlib import Path
import subprocess
import time

ALWAYS = ("BlueBubbles", "Google Chrome", "WeChat")
# WhatsApp does not report when it has finished syncing.
SYNC_SECONDS = 90


def running(app):
    return not subprocess.run(["pgrep","-x","-U",str(os.getuid()),app],
                              stdout=subprocess.DEVNULL, timeout=10).returncode


def on_screen():
    """chrome-switch-watcher.py quits Chrome while another user's session is on screen."""
    return os.stat("/dev/console").st_uid == os.getuid()


def keep_open():
    if not on_screen():
        return
    for app in ALWAYS:
        if Path(f"/Applications/{app}.app").exists() and not running(app):
            print("opening", app, flush=True)
            subprocess.run(["open","-g","-a",app], check=True, timeout=30)


@contextmanager
def whatsapp_synced():
    """Let WhatsApp sync, then quit it if it was closed beforehand."""
    if running("WhatsApp") or not on_screen():
        yield
        return
    subprocess.run(["open","-g","-j","-a","WhatsApp"], check=True, timeout=30)
    try:
        time.sleep(SYNC_SECONDS)
        yield
    finally:
        from AppKit import NSRunningApplication
        for app in NSRunningApplication.runningApplicationsWithBundleIdentifier_("net.whatsapp.WhatsApp"):
            app.terminate()
