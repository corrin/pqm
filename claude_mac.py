"""Operate a single task window in your normal Chrome profile on macOS."""
from contextlib import contextmanager
import os
import json
from pathlib import Path
from zipfile import ZipFile, is_zipfile
import subprocess
import time
from datetime import timedelta

from claude_export import SETTINGS, ExportError, wait_mail, download_link, enrolled, parts

PRIVACY = SETTINGS.rsplit("/",1)[0]
EXPORT_PAGES = (SETTINGS,PRIVACY)


def navigate(window, link):
    from ApplicationServices import AXUIElementCreateApplication, AXUIElementSetAttributeValue
    from Quartz import CGEventCreateKeyboardEvent, CGEventPostToPid
    from wechat import attr
    pid = int(os.readlink(enrolled()/"SingletonLock").rsplit("-",1)[1])
    app = AXUIElementCreateApplication(pid)
    fields = [node for node,role in nodes(window,attr,chrome=True)
              if role == "AXTextField" and attr(node,"AXDescription") == "Address and search bar"]
    if len(fields) != 1:
        raise ExportError("ClaudeAddressUnavailable")
    field = fields[0]
    AXUIElementSetAttributeValue(field,"AXFocused",True)
    wait_for(lambda: attr(app,"AXFocusedUIElement")==field,3)
    AXUIElementSetAttributeValue(field,"AXValue",link)
    if (attr(field,"AXValue") != link or attr(app,"AXFocusedWindow") != window
            or attr(app,"AXFocusedUIElement") != field):
        raise ExportError("ClaudeFocusChanged")
    for down in (True,False):
        CGEventPostToPid(pid,CGEventCreateKeyboardEvent(None,36,down))


def save_download(window, link, path):
    if not download_link(link):
        raise ExportError("ClaudeDownloadOrigin")
    root = enrolled()
    profile = json.loads((root/"Local State").read_bytes())["profile"]["last_used"]
    if profile not in ("Default",) and not (profile.startswith("Profile ") and profile[8:].isdigit()):
        raise ExportError("ClaudeProfileUnavailable")
    prefs = json.loads((root/profile/"Preferences").read_bytes())
    folder = Path(prefs.get("download",{}).get("default_directory",Path.home()/"Downloads"))
    before = set(folder.iterdir())
    navigate(window,link)

    def completed():
        candidates = [p for p in folder.iterdir() if p not in before and not p.is_symlink()
                      and p.suffix.lower() in (".zip",".json") and p.is_file()]
        if len(candidates) > 1:
            raise ExportError("ClaudeAmbiguousDownload")
        if candidates:
            return candidates[0]

    source = wait_for(completed,120)
    if is_zipfile(source):
        with ZipFile(source) as archive:
            if not any(Path(name).name == "conversations.json" for name in archive.namelist()):
                raise ExportError("ClaudeInvalidArchive")
    else:
        parts(source)
    source.chmod(0o600)
    source.replace(path)


def nodes(root, attr, *, chrome=False):
    stack = [root]
    for _ in range(3500):
        if not stack:
            return
        item = stack.pop()
        role = attr(item,"AXRole")
        yield item,role
        if chrome and role == "AXWebArea":
            continue
        stack.extend(attr(item,"AXChildren") or [])
    raise ExportError("ClaudePageTooLarge")


def wait_for(fn, timeout=25):
    until = time.monotonic()+timeout
    while time.monotonic() < until:
        value = fn()
        if value:
            return value
        time.sleep(.4)
    raise ExportError("ClaudeControlUnavailable")


def press(node):
    from ApplicationServices import AXUIElementPerformAction
    if AXUIElementPerformAction(node,"AXPress"):
        raise ExportError("ClaudePressFailed")


def control(window, role, name):
    from wechat import attr
    area,current = window_page(window,attr)
    if current.startswith("https://claude.ai/login"):
        raise ExportError("ClaudeSignInRequired")
    if current not in EXPORT_PAGES:
        return None
    matches = [node for node,r in nodes(area,attr) if r == role
               and (attr(node,"AXDescription") or attr(node,"AXTitle")) == name
               and attr(node,"AXEnabled")]
    if len(matches) == 1:
        return matches[0]


def type_digits(window, node, value):
    from ApplicationServices import AXUIElementCreateApplication, AXUIElementSetAttributeValue
    from Quartz import CGEventCreateKeyboardEvent, CGEventKeyboardSetUnicodeString, CGEventPostToPid
    from wechat import attr
    pid = int(os.readlink(enrolled()/"SingletonLock").rsplit("-",1)[1])
    app = AXUIElementCreateApplication(pid)
    AXUIElementSetAttributeValue(node,"AXFocused",True)
    wait_for(lambda: attr(app,"AXFocusedUIElement")==node,3)
    for digit in value:
        if attr(app,"AXFocusedWindow")!=window or attr(app,"AXFocusedUIElement")!=node:
            raise ExportError("ClaudeFocusChanged")
        for down in (True,False):
            event = CGEventCreateKeyboardEvent(None,0,down)
            CGEventKeyboardSetUnicodeString(event,1,digit)
            CGEventPostToPid(pid,event)
        time.sleep(.06)


def set_range(window,day):
    from wechat import attr
    press(wait_for(lambda: control(window,"AXRadioButton","Custom")))
    for bound,target in (("From",day),("To",day+timedelta(days=1))):
        for unit in ("year","month","day"):
            name = unit+", "+bound
            field = wait_for(lambda: control(window,"AXIncrementor",name))
            value = getattr(target,unit)
            if attr(field,"AXValue")!=value:
                type_digits(window,field,f"{value:02d}")
                wait_for(lambda: attr(field,"AXValue")==value,3)
    for bound,target in (("From",day),("To",day+timedelta(days=1))):
        for unit in ("year","month","day"):
            field = control(window,"AXIncrementor",unit+", "+bound)
            if not field or attr(field,"AXValue")!=getattr(target,unit):
                raise ExportError("ClaudeDateMismatch")


def request(window,day,mail,cfg,pending):
    from claude_export import request_marker
    set_range(window,day)
    button = wait_for(lambda: control(window,"AXButton","Export"))
    marker = request_marker(mail,cfg,pending)
    press(button)
    confirm(window,mail,cfg,marker)
    return marker


def confirm(window,mail,cfg,marker):
    send = wait_for(lambda: control(window,"AXButton","Send code"),15)
    if not cfg.get("export_code_subject"):
        raise ExportError("ClaudeVerificationRequired")
    press(send)
    code = wait_mail(mail,cfg,marker,"code",120)
    field = wait_for(lambda: control(window,"AXTextField","Confirmation code"))
    type_digits(window,field,code)
    press(wait_for(lambda: control(window,"AXButton","Continue")))


def window_page(window, attr):
    for item,role in nodes(window,attr,chrome=True):
        if role == "AXWebArea":
            url = str(attr(item,"AXURL") or "")
            if url.startswith("https://"):
                return item,url
    return None,""


def close_window(window, attr, press):
    tabs = [node for node,role in nodes(window,attr,chrome=True)
            if attr(node,"AXSubrole") == "AXTabButton"]
    if len(tabs) != 1:
        raise ExportError("ClaudeWindowChanged")
    close = attr(window,"AXCloseButton")
    if not close or press(close,"AXPress"):
        raise ExportError("ClaudeCloseFailed")


@contextmanager
def task_window(url=SETTINGS):
    from AppKit import NSRunningApplication
    from Quartz import CGSessionCopyCurrentDictionary
    from ApplicationServices import (AXUIElementCreateApplication, AXUIElementPerformAction,
                                     AXUIElementSetAttributeValue)
    from wechat import attr
    directory = enrolled()
    if (CGSessionCopyCurrentDictionary() or {}).get("CGSSessionScreenIsLocked"):
        raise ExportError("ClaudeDesktopLocked")
    lock = directory/"SingletonLock"
    def running():
        if not lock.is_symlink():
            return None
        pid = int(os.readlink(lock).rsplit("-",1)[1])
        chrome = NSRunningApplication.runningApplicationWithProcessIdentifier_(pid)
        if not chrome or chrome.bundleIdentifier() != "com.google.Chrome":
            return None
        app = AXUIElementCreateApplication(pid)
        AXUIElementSetAttributeValue(app,"AXEnhancedUserInterface",True)
        return app
    app = running()
    old = attr(app,"AXWindows") if app else []
    if old is None or any(attr(window,"AXRole") != "AXWindow" for window in old):
        raise ExportError("ClaudeWindowsUnavailable")
    old = list(old)
    subprocess.run(["open","-na","Google Chrome","--args",
                    "--new-window",url],check=True)
    app = app or wait_for(running)
    def matches(current):
        if current == url:
            return True
        if not url.startswith("https://claude.ai/"):
            return False
        if current.startswith("https://claude.ai/login"):
            return True
        if url == SETTINGS:
            return current in EXPORT_PAGES
        return current.split("#",1)[0] == "https://claude.ai/new"

    # Chrome exposes AXDocument before the page's accessibility tree is ready.
    window = None
    def opened():
        nonlocal window
        for candidate in attr(app,"AXWindows") or []:
            if candidate in old or (window is not None and candidate != window):
                continue
            if attr(candidate,"AXRole") != "AXWindow":
                continue
            if matches(str(attr(candidate,"AXDocument") or "")):
                window = candidate
            area, current = window_page(candidate,attr)
            if matches(current):
                window = candidate
                return area
        return None
    try:
        area = wait_for(opened)
        if window_page(window,attr)[1].startswith("https://claude.ai/login"):
            raise ExportError("ClaudeSignInRequired")
        yield window,area
    finally:
        if window is not None and window in (attr(app,"AXWindows") or []):
            close_window(window,attr,AXUIElementPerformAction)
            wait_for(lambda: window not in (attr(app,"AXWindows") or []),5)
