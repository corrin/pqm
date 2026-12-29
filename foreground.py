"""Sample foreground applications in an interactive desktop session."""
import ctypes as ct
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import time
from ctypes import wintypes as wt
from datetime import UTC, datetime
from pathlib import Path

from collector import ROOT

if sys.platform == 'win32':
    user = ct.WinDLL('user32')
    kernel = ct.WinDLL('kernel32')
    user.GetForegroundWindow.restype = wt.HWND
    user.GetWindowThreadProcessId.argtypes = [wt.HWND, ct.POINTER(wt.DWORD)]
    kernel.OpenProcess.restype = wt.HANDLE
    kernel.QueryFullProcessImageNameW.argtypes = [wt.HANDLE, wt.DWORD, wt.LPWSTR, ct.POINTER(wt.DWORD)]
    kernel.CloseHandle.argtypes = [wt.HANDLE]


def x11_application():
    def prop(*args):
        return subprocess.check_output(["xprop",*args], text=True, timeout=3,
                                       stderr=subprocess.DEVNULL)
    try:
        window = re.search(r"\b0x[0-9a-f]+\b",prop("-root","_NET_ACTIVE_WINDOW"),re.I)
        if not window or not int(window[0],16):
            return None
        pid = re.search(r"= (\d+)\s*$",prop("-id",window[0],"_NET_WM_PID"))
        if pid:
            path = Path("/proc",pid[1],"exe").resolve(strict=True)
            info = path.stat()
            return f"{info.st_dev}/{info.st_ino}",path.name
    except subprocess.SubprocessError:
        return None


def foreground():
    if sys.platform.startswith("linux"):
        return x11_application()
    if sys.platform == 'darwin':
        from AppKit import NSWorkspace
        import objc
        with objc.autorelease_pool():
            app = NSWorkspace.sharedWorkspace().frontmostApplication()
            if app and app.bundleIdentifier():
                return str(app.bundleIdentifier()), str(app.localizedName())
        return None
    pid = wt.DWORD()
    handle = user.GetForegroundWindow()
    if not handle or not user.GetWindowThreadProcessId(handle, ct.byref(pid)):
        return None
    process = kernel.OpenProcess(0x1000, False, pid)
    if not process:
        return None
    try:
        buf = ct.create_unicode_buffer(32768)
        size = wt.DWORD(len(buf))
        if kernel.QueryFullProcessImageNameW(process, 0, buf, ct.byref(size)):
            path = Path(buf.value)
            info = path.stat()
            return f'{info.st_dev}/{info.st_ino}', path.name
    finally:
        kernel.CloseHandle(process)


def check_desktop():
    if sys.platform.startswith("linux") and (not os.environ.get("DISPLAY")
            or os.environ.get("WAYLAND_DISPLAY") or not shutil.which("xprop")):
        raise RuntimeError("Foreground sampling requires an X11 desktop with xprop")


def sample():
    check_desktop()
    with sqlite3.connect(ROOT/'foreground.db') as db:
        db.execute('create table if not exists samples(at text primary key, file_id text, app text)')
        while True:
            try:
                item = foreground()
            except OSError:
                item = None
            if item:
                db.execute('insert into samples values(?,?,?)', (datetime.now(UTC).isoformat(), *item))
                db.commit()
            time.sleep(15)


if __name__ == "__main__":
    sample()
