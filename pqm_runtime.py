"""Shared collector paths and owner-only credential files."""
from datetime import UTC, datetime
import json
import os
from pathlib import Path
import re
import stat
import sys
from tempfile import NamedTemporaryFile
import traceback


def data_dir():
    configured = os.environ.get("PQM_DATA_DIR")
    if configured:
        path = Path(configured).expanduser()
        if not path.is_absolute():
            raise ValueError("PQM_DATA_DIR must be absolute")
        return path
    return Path.home() / (".chatlog-data" if sys.platform == "win32" else ".pqm-activity")


ROOT = data_dir()


def log_failure(source, exc):
    """Log where a failure happened and return its type. The message is left out: it can hold private text."""
    trail = " < ".join(f"{Path(f.filename).name}:{f.lineno}" for f in reversed(traceback.extract_tb(exc.__traceback__)))
    status = getattr(getattr(exc,"response",None),"status_code",None)
    code = getattr(exc,"code",None)
    print(datetime.now(UTC).isoformat(),source,type(exc).__name__,*([f"HTTP {status}"] if status else []),
          *([code] if isinstance(code,str) and re.fullmatch("[A-Z_]{1,60}",code) else []),trail,
          file=sys.stderr,flush=True)
    return type(exc).__name__


def log_chrome_failure(source, message):
    """Log the error type and script lines from an extension's stack trace, without the error's own text."""
    stack = message.get("stack") or ""
    kind = re.match(r"\w+",stack)
    trail = " < ".join(f"{name}:{line}" for name,line in re.findall(r"(\w+\.js):(\d+)",stack))
    print(datetime.now(UTC).isoformat(),source,message["reason"],kind[0] if kind else "",trail,
          file=sys.stderr,flush=True)


def chrome_log():
    """Chrome discards what a native host writes to stderr, so keep it in chrome.log."""
    sys.stderr = (ROOT/"chrome.log").open("a",encoding="utf8",buffering=1)


def private_dir(path):
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    info = path.lstat()
    if not stat.S_ISDIR(info.st_mode) or (os.name == "posix" and
            (info.st_uid != os.getuid() or info.st_mode & 0o077)):
        raise PermissionError("Collector directory must be private")


def private_text(path):
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    with os.fdopen(os.open(path, flags), encoding="utf-8-sig") as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or (os.name == "posix" and
                (info.st_uid != os.getuid() or info.st_mode & 0o077)):
            raise PermissionError("Collector credential must be private")
        return stream.read()


def config():
    return json.loads(private_text(ROOT/"config.json"))


def save_private(path, value):
    private_dir(path.parent)
    with NamedTemporaryFile(mode="w", dir=path.parent, encoding="utf8", delete=False) as stream:
        temp = Path(stream.name)
        try:
            json.dump(value, stream)
            stream.close()
            temp.replace(path)
        finally:
            temp.unlink(missing_ok=True)


if sys.stderr is None:
    # pythonw has no console, so Windows would discard all output, tracebacks included.
    private_dir(ROOT)
    sys.stdout = sys.stderr = (ROOT/(Path(sys.argv[0]).stem+".log")).open("a",encoding="utf8",buffering=1)
