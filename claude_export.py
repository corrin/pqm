"""Daily Claude account export through the user's Chrome profile and read-only Gmail."""
from base64 import urlsafe_b64decode
from contextlib import contextmanager
from datetime import UTC, date, datetime
from email import policy
from email.parser import BytesParser
from email.utils import parsedate_to_datetime
from html import unescape
import json
import os
import re
import time
from urllib.parse import urlsplit
from zipfile import ZipFile, is_zipfile

from claude_export_probe import read_chats, review_items
from collector import neon_row
from pqm_runtime import ROOT, save_private


READY = "your data is ready for download"
CLAUDE_MAIL = "mail.anthropic.com"
GMAIL = "https://gmail.googleapis.com/gmail/v1/users/me/messages"
EXPORT_SUBJECT = "Your Claude confirmation code"


class ExportError(Exception):
    """Messages are fixed health codes, never provider data."""


def download_link(link):
    url = urlsplit(link)
    return (url.scheme == "https" and url.netloc == "claude.ai"
            and re.search("download|export", url.path, re.I))


def mail_value(raw, cfg, since, kind):
    msg = BytesParser(policy=policy.default).parsebytes(raw)
    sender = msg["From"]
    if not sender or len(sender.addresses) != 1:
        return
    address = sender.addresses[0].addr_spec.lower()
    expected = cfg["sender"].lower()
    if expected == CLAUDE_MAIL:
        if not re.fullmatch(r"no-reply(?:-[a-z0-9_-]+)?@mail\.anthropic\.com", address):
            return
    elif address != expected or address.split("@")[-1] not in ("anthropic.com","claude.ai"):
        return
    subject = str(msg["Subject"] or "").strip().lower()
    if kind == "link":
        if READY not in subject:
            return
    elif not cfg.get("export_code_subject") or subject != cfg["export_code_subject"].lower():
        return
    try:
        sent = parsedate_to_datetime(str(msg["Date"]))
        if not sent.tzinfo or sent.timestamp() < since or sent.timestamp() > time.time()+60:
            return
    except (ValueError, TypeError, OverflowError):
        return
    body = "\n".join(part.get_content() for part in msg.walk()
                     if part.get_content_type() in ("text/plain","text/html")
                     and not part.is_attachment())
    if kind == "code":
        plain = " ".join(unescape(re.sub("<[^>]+>", " ", body)).split())
        if "export" not in (subject + plain.lower()):
            return
        if expected == CLAUDE_MAIL:
            if subject != EXPORT_SUBJECT.lower() or "start a data export" not in plain.lower():
                return
            values = set(re.findall(r"\b[0-9]{8}\b", plain))
        else:
            values = set(re.findall(r"\b[0-9]{6,8}\b", plain))
    else:
        values = set()
        for link in re.findall(r"""https://[^\s"'<>]+""", unescape(body)):
            link = link.rstrip(".,;)")
            if download_link(link):
                values.add(link)
    if len(values) == 1:
        return values.pop()
    raise ExportError("ClaudeAmbiguousMail")


@contextmanager
def mailbox(cfg):
    """Yield an HTTP client signed in to the enrolled Google account."""
    from google_people import connect
    with connect(cfg["mailbox"]) as people:
        yield people.client


def search(mail, query, limit=100):
    page = mail.get(GMAIL, params=dict(q=query, maxResults=limit)).raise_for_status().json()
    return [m["id"] for m in page.get("messages", [])]


def gmail_check(address):
    """Exercise the scheduled job's sign-in and search without fetching messages."""
    try:
        with mailbox(dict(mailbox=address)) as mail:
            search(mail, "from:"+CLAUDE_MAIL, 1)
        print("ClaudeGmailReady")
        return 0
    except Exception as exc:
        print("ClaudeMailCheck", type(exc).__name__)
    return 1


def wait_mail(mail, cfg, marker, kind, timeout):
    deadline = time.monotonic() + timeout
    seen = set()
    while True:
        # Gmail lists newest first, so a resent code wins over the one it replaced.
        for mid in search(mail, f"from:{cfg['sender']} after:{marker['since']-1}"):
            if mid in seen:
                continue
            raw = mail.get(GMAIL+"/"+mid, params=dict(format="raw")).raise_for_status().json()["raw"]
            value = mail_value(urlsafe_b64decode(raw+"=="), cfg, marker["since"], kind)
            if value:
                return value
            seen.add(mid)
        if time.monotonic() >= deadline:
            raise ExportError("ClaudeCodeTimeout" if kind == "code" else "ClaudeExportPending")
        time.sleep(10)


def request_marker(cfg, pending):
    marker = dict(since=int(time.time()), account=cfg["account_uuid"])
    # A lost click acknowledgement must not submit a second export on restart.
    with pending.open("x") as stream:
        json.dump(marker, stream)
    return marker


def parts(path):
    if is_zipfile(path):
        return [(path, None)]
    if path.stat().st_size > 1024**2:
        raise ExportError("ClaudeInvalidManifest")
    links = []

    def visit(value):
        if isinstance(value, dict):
            for entry in value.values():
                visit(entry)
        elif isinstance(value, list):
            for entry in value:
                visit(entry)
        elif isinstance(value, str) and "://" in value:
            if not download_link(value):
                raise ExportError("ClaudeDownloadOrigin")
            if value not in links:
                links.append(value)

    manifest = json.loads(path.read_bytes())
    if isinstance(manifest, dict) and "data_files" in manifest:
        files = manifest["data_files"]
        if (not isinstance(files, list) or manifest.get("total_files") != len(files)
                or any(not isinstance(f, dict) or not f.get("category") for f in files)):
            raise ExportError("ClaudeInvalidManifest")
        conversations = [f for f in files if f["category"] == "conversations"]
        for i, item in enumerate(conversations):
            if item.get("part") != i or not isinstance(item.get("export_url"), str):
                raise ExportError("ClaudeInvalidManifest")
            visit(item["export_url"])
        if len(links) != len(conversations):
            raise ExportError("ClaudeInvalidManifest")
    else:
        visit(manifest)
    if not 1 <= len(links) <= 32:
        raise ExportError("ClaudeInvalidManifest")
    return [(path.with_suffix(f".{i}.zip"), link) for i,link in enumerate(links)]


def accept_download(source, path):
    if source.is_symlink() or not source.is_file() or source.suffix.lower() not in (".zip",".json"):
        raise ExportError("ClaudeInvalidArchive")
    if is_zipfile(source):
        with ZipFile(source) as archive:
            if not any(name.rsplit("/",1)[-1] == "conversations.json" for name in archive.namelist()):
                raise ExportError("ClaudeInvalidArchive")
    else:
        parts(source)
    source.chmod(0o600)
    source.replace(path)


def export_link(day, cfg, pending, request):
    with mailbox(cfg) as mail:
        if pending.exists():
            marker = json.loads(pending.read_text())
            if marker["account"] != cfg["account_uuid"]:
                raise ExportError("ClaudeRequestMismatch")
        elif request is None:
            raise ExportError("ClaudeRequestMismatch")
        else:
            marker = request(day, mail, cfg, pending)
        return wait_mail(mail, cfg, marker, "link", 180)


def fetch(day, cfg, pending, archive, browser):
    if cfg.get("automation_permitted") is not True:
        raise ExportError("ClaudeAutomationPermissionRequired")
    if cfg["sender"] != CLAUDE_MAIL and not re.fullmatch(r"[\w.+-]+@(?:anthropic\.com|claude\.ai)", cfg["sender"]):
        raise ExportError("ClaudeMailSender")
    if browser is None:
        raise ExportError("ClaudeArchiveRequired")
    # Links expire after 24 hours and work once. Starting over requests a new export.
    from claude_web import REQUEST_SECONDS
    waiting, limit = (archive,86400) if archive.exists() else (pending,REQUEST_SECONDS)
    if waiting.exists() and time.time()-waiting.stat().st_mtime > limit:
        cleanup(archive)
    try:
        if not archive.exists():
            browser.download(export_link(day,cfg,pending,browser.request),archive)
        for part, link in parts(archive):
            if not part.exists():
                browser.download(link,part)
        pending.unlink(missing_ok=True)
    except ExportError as exc:
        if str(exc) == "ClaudeLinkUsed":
            cleanup(archive)
        raise


def deliver(root, day, cfg, writer, browser=None):
    """Return the stored turns and the number of records that could not be read."""
    target = date.fromisoformat(day)
    if not isinstance(cfg.get("account_uuid"), str) or not cfg["account_uuid"].strip():
        raise ExportError("ClaudeAccountRequired")
    folder = root/"claude-exports"
    folder.mkdir(mode=0o700, exist_ok=True)
    archive = folder/(target.isoformat()+".zip")
    pending = archive.with_suffix(".pending")
    done = archive.with_suffix(".done")
    if done.exists():
        receipt = json.loads(done.read_text())
        if receipt["account"] != cfg["account_uuid"]:
            raise ExportError("ClaudeRequestMismatch")
        cleanup(archive)
        return receipt["count"], receipt.get("issues",1)
    if not archive.exists() or any(not part.exists() for part,_ in parts(archive)):
        fetch(target, cfg, pending, archive, browser)
    chats = []
    for part,_ in parts(archive):
        if not is_zipfile(part):
            raise ExportError("ClaudeInvalidArchive")
        batch = read_chats(part)
        if not isinstance(batch, list):
            raise ExportError("ClaudeInvalidArchive")
        chats.extend(batch)
    summary, items = review_items(chats, target, cfg["account_uuid"])
    print(day, "export", *(f"{k}={summary[k]}" for k in ("archive_issues","textless_turns","missing_replies")), flush=True)
    if not items:
        if summary["scheduled_turns"] and not summary["candidate_turns"] and not summary["archive_issues"]:
            save_private(done, dict(account=cfg["account_uuid"], count=0, issues=0))
            cleanup(archive)
            return 0, 0
        raise ExportError("ClaudeNoVerifiedTurns")
    result = neon_row(writer.client, writer.key,
        "select collector.claude_export($1::date,$2::jsonb,$3::integer) as n",
        [day, json.dumps(items), summary["archive_issues"]])
    if result["n"] is None or int(result["n"]) != len(items):
        raise ExportError("ClaudeReviewRetained")
    temp = done.with_suffix(".tmp")
    temp.write_text(json.dumps(dict(account=cfg["account_uuid"], count=len(items),
                                    issues=summary["archive_issues"])))
    os.replace(temp, done)
    cleanup(archive)
    return len(items), summary["archive_issues"]


def cleanup(archive):
    if archive.exists():
        for part,_ in parts(archive):
            if part != archive:
                part.unlink(missing_ok=True)
        archive.unlink()
    archive.with_suffix(".pending").unlink(missing_ok=True)
