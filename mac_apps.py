"""Open the Mac apps that collection relies on."""
from contextlib import contextmanager
import ctypes
from datetime import UTC, datetime
import os
from pathlib import Path
import subprocess
import time

ALWAYS = ("BlueBubbles", "Google Chrome", "WeChat")
# WhatsApp does not report when it has finished syncing.
SYNC_SECONDS = 90
CHROME_SOURCES = {"chatgpt-web":"ChatGPT in Chrome", "claude-web":"Claude in Chrome", "facebook":"Messenger"}


def running(app):
    return not subprocess.run(["pgrep","-x","-U",str(os.getuid()),app],
                              stdout=subprocess.DEVNULL, timeout=10).returncode


def on_screen():
    """chrome-switch-watcher.py quits Chrome while another user's session is on screen."""
    return os.stat("/dev/console").st_uid == os.getuid()


def keychain_open():
    """Whether the login Keychain is unlocked. Reads its status only and never prompts."""
    security = ctypes.CDLL("/System/Library/Frameworks/Security.framework/Security")
    security.SecKeychainSetUserInteractionAllowed(False)
    status = ctypes.c_uint32()
    return not security.SecKeychainGetStatus(None,ctypes.byref(status)) and bool(status.value & 1)


def report_locked():
    import httpx
    from collector import Writer
    now = datetime.now(UTC).isoformat()
    with httpx.Client(timeout=30,trust_env=False) as client:
        writer = Writer(client)
        for source,label in CHROME_SOURCES.items():
            writer.send(source,label,"scan",[None,now,None,"KeychainLocked"])


def keep_open():
    if not on_screen():
        return
    for app in ALWAYS:
        if Path(f"/Applications/{app}.app").exists() and not running(app):
            # Chrome cannot decrypt its saved sign-ins while the Keychain is locked, and may discard them.
            if app == "Google Chrome" and not keychain_open():
                print("Chrome stays closed while the Keychain is locked", flush=True)
                report_locked()
                continue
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
