"""Foreground samples in the interactive user's Windows session."""
import ctypes as ct
import sqlite3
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


def foreground():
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


def sample():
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
