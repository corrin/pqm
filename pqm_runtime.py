"""Shared collector paths and owner-only credential files."""
import json
import os
from pathlib import Path
import stat
import sys
from tempfile import NamedTemporaryFile


def data_dir():
    configured = os.environ.get("PQM_DATA_DIR")
    if configured:
        path = Path(configured).expanduser()
        if not path.is_absolute():
            raise ValueError("PQM_DATA_DIR must be absolute")
        return path
    return Path.home() / (".chatlog-data" if sys.platform == "win32" else ".pqm-activity")


ROOT = data_dir()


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
