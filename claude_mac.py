"""Operate a single task window in your normal Chrome profile on macOS."""
from contextlib import contextmanager
import os
import subprocess
import time

from claude_export import ExportError
from collector import chrome_root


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
def task_window(url):
    from AppKit import NSRunningApplication
    from Quartz import CGSessionCopyCurrentDictionary
    from ApplicationServices import (AXUIElementCreateApplication, AXUIElementPerformAction,
                                     AXUIElementSetAttributeValue)
    from wechat import attr
    directory = chrome_root()
    if not (directory/"Local State").is_file():
        raise ExportError("ClaudeProfileUnavailable")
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
