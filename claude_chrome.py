"""Request and download the Claude export through PQM's Chrome extension.

The extension works with the screen locked. Accessibility control of Chrome does not.
"""
import re
from datetime import UTC, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from claude_export import ExportError, accept_download, download_link, request_marker, wait_mail
from pqm_runtime import ROOT

NZ = ZoneInfo("Pacific/Auckland")


class Browser:
    def __init__(self, ask):
        self.ask = ask

    def step(self, name, **values):
        reply = self.ask(dict(step=name,**values))
        if reply.get("ok") is not True:
            reason = str(reply.get("error"))
            if reply.get("detail"):
                print("claude",name,reason,repr(str(reply["detail"])[:1500]),flush=True)
            raise ExportError(reason if re.fullmatch("Claude[A-Za-z0-9]{1,40}",reason) else "ClaudeBrowserFailed")
        return reply

    def request(self, day, mail, cfg, pending):
        if not cfg.get("export_code_subject"):
            raise ExportError("ClaudeVerificationRequired")
        self.step("range",**{"from":day.isoformat(),"to":(day+timedelta(days=1)).isoformat()})
        marker = request_marker(cfg,pending)
        if self.step("export").get("code"):
            self.step("code",code=wait_mail(mail,cfg,marker,"code",120))
        return marker

    def download(self, link, path):
        if not download_link(link):
            raise ExportError("ClaudeDownloadOrigin")
        accept_download(Path(self.step("download",link=link)["path"]),path)


def requested():
    folder = ROOT/"claude-exports"
    return next(iter(sorted(folder.glob("*.requested"))),None)


def run(ask):
    """Collect one due or requested day. Returns without using the browser otherwise."""
    from claude_web import collect, due_day
    if not (ROOT/"claude-export.json").is_file():
        return
    import fcntl
    with (ROOT/"claude-chrome.lock").open("a") as lock:
        try:
            fcntl.flock(lock,fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return
        manual = requested()
        day = manual.stem if manual else due_day(datetime.now(UTC))
        if day:
            if manual:
                manual.unlink()
            (ROOT/"claude-exports").mkdir(mode=0o700,exist_ok=True)
            (ROOT/"claude-exports"/(day+".tried")).touch()
            # Health describes yesterday. An older day would hide its result.
            yesterday = datetime.now(NZ).date()-timedelta(days=1)
            collect(day,browser=Browser(ask),report=day>=yesterday.isoformat())
