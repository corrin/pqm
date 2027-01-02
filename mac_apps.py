"""Open the Mac apps that collection relies on."""
import ctypes
from datetime import UTC, datetime
import os
from pathlib import Path
import subprocess
import time

ALWAYS = ("BlueBubbles", "Google Chrome", "WeChat", "WhatsApp")
CHROME_SOURCES = {"chatgpt-web":"ChatGPT in Chrome", "claude-web":"Claude in Chrome", "facebook":"Messenger"}


def running(app):
    return not subprocess.run(["pgrep","-x","-U",str(os.getuid()),app],
                              stdout=subprocess.DEVNULL, timeout=10).returncode


def on_screen():
    """chrome-switch-watcher.py quits Chrome while another user's session is on screen."""
    return os.stat("/dev/console").st_uid == os.getuid()


def screen_locked():
    import Quartz
    return bool((Quartz.CGSessionCopyCurrentDictionary() or {}).get("CGSSessionScreenIsLocked"))


def wake():
    """Restarting PQM removes its virtual display, which macOS treats as display sleep and locks the screen.
    Waking the display clears the lock when no password is required. Locked apps hide their windows."""
    subprocess.run(["/usr/bin/caffeinate","-u","-t","2"], check=True, timeout=10)


def keychain_open():
    """Whether the login Keychain is unlocked. Reads its status only and never prompts."""
    security = ctypes.CDLL("/System/Library/Frameworks/Security.framework/Security")
    security.SecKeychainSetUserInteractionAllowed(False)
    status = ctypes.c_uint32()
    return not security.SecKeychainGetStatus(None,ctypes.byref(status)) and bool(status.value & 1)


locked_reported = None


def report_locked():
    """Hourly, because every report wakes the database."""
    global locked_reported
    if locked_reported and time.monotonic()-locked_reported < 3600:
        return
    import httpx
    from collector import Writer
    now = datetime.now(UTC).isoformat()
    with httpx.Client(timeout=30,trust_env=False) as client:
        writer = Writer(client)
        for source,label in CHROME_SOURCES.items():
            writer.send(source,label,"scan",[None,now,None,"KeychainLocked"])
    locked_reported = time.monotonic()


def fire_chrome_timers():
    """Make each extension's hourly timer fire in 30 seconds. Chrome itself is never opened here."""
    import chatgpt_native
    import messenger_native
    import strava_native
    if not running("Google Chrome"):
        return
    for origin in (messenger_native.origin(),chatgpt_native.ORIGIN,strava_native.ORIGIN):
        subprocess.run(["open","-g","-a","Google Chrome",origin+"run.html"], check=True, timeout=30)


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
