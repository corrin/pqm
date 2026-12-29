"""Daily Claude account export through a dedicated browser profile and read-only mail."""
from datetime import UTC, date, datetime, timedelta
from email import policy
from email.parser import BytesParser
from email.utils import parsedate_to_datetime
from html import unescape
import imaplib
import json
import os
import re
import ssl
import warnings
from getpass import getpass, GetPassWarning
import time
from urllib.parse import urlsplit
from zipfile import is_zipfile

import certifi

from claude_export_probe import read_chats, review_items
from collector import MAC, neon_row
from pqm_runtime import ROOT, private_text, save_private


SETTINGS = "https://claude.ai/new#settings/data-privacy-controls/export-data"
READY = "your data is ready for download"
CLAUDE_MAIL = "mail.anthropic.com"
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


def connect_imap(host):
    context = ssl.create_default_context(cafile=certifi.where())
    return imaplib.IMAP4_SSL(host, ssl_context=context, timeout=20)


def mail_password(cfg):
    try:
        saved = json.loads(private_text(ROOT/"claude-mail.json"))
        if (saved["mailbox"],saved["imap_host"]) != (cfg["mailbox"],cfg["imap_host"]):
            raise ExportError("ClaudeMailAccountMismatch")
        if not isinstance(saved["password"],str) or not saved["password"]:
            raise ExportError("ClaudeMailPasswordMissing")
        return saved["password"]
    except (OSError, ValueError, KeyError, TypeError):
        raise ExportError("ClaudeMailCredentialUnavailable") from None


def mailbox(cfg, password=None):
    if cfg["mailbox"].lower().endswith("@gmail.com") and cfg["imap_host"] != "imap.gmail.com":
        raise ExportError("ClaudeGmailHost")
    if password is None:
        password = mail_password(cfg)
    mail = connect_imap(cfg["imap_host"])
    try:
        mail.login(cfg["mailbox"], password)
        if mail.select("INBOX", readonly=True)[0] != "OK":
            raise ExportError("ClaudeInboxUnavailable")
        return mail
    except Exception:
        mail.shutdown()
        raise


def gmail_check(address, *, setup=False):
    """Exercise the scheduled job's connection and search without fetching message bodies."""
    try:
        cfg = dict(imap_host="imap.gmail.com", mailbox=address)
        password = None
        if setup:
            with warnings.catch_warnings():
                warnings.simplefilter("error", GetPassWarning)
                password = getpass("Gmail app password: ").replace(" ","")
            if not password:
                raise ExportError("ClaudeMailPasswordMissing")
        with mailbox(cfg, password) as mail:
            cursor = int(mail.response("UIDNEXT")[1][0])
            int(mail.response("UIDVALIDITY")[1][0])
            status, _ = mail.uid("SEARCH", None, "UID", f"{cursor}:*", "FROM", '"'+CLAUDE_MAIL+'"')
            if status != "OK":
                raise ExportError("ClaudeMailSearch")
            if setup:
                save_private(ROOT/"claude-mail.json",dict(cfg,password=password))
            print("ClaudeGmailReady", mail.sock.version())
            return 0
    except ExportError as exc:
        print(str(exc))
    except Exception as exc:
        print("ClaudeMailCheck", type(exc).__name__)
    return 1


def wait_mail(mail, cfg, marker, kind, timeout):
    deadline = time.monotonic() + timeout
    while True:
        mail.noop()
        status, data = mail.uid("SEARCH", None, "UID", f"{marker['next']}:*",
                                "FROM", '"'+cfg["sender"]+'"')
        if status != "OK":
            raise ExportError("ClaudeMailSearch")
        for uid in reversed(data[0].split()):
            # IMAP ranges include the last message even when UIDNEXT exceeds it.
            if int(uid) < marker["next"]:
                continue
            status, parts = mail.uid("FETCH", uid, "(BODY.PEEK[])")
            if status != "OK" or not isinstance(parts[0], tuple):
                raise ExportError("ClaudeMailFetch")
            value = mail_value(parts[0][1], cfg, marker["since"], kind)
            if value:
                return value
        if time.monotonic() >= deadline:
            raise ExportError("ClaudeCodeTimeout" if kind == "code" else "ClaudeExportPending")
        time.sleep(10)


def set_range(page, day):
    custom = page.get_by_role("radio", name="Custom", exact=True)
    if not custom.is_visible():
        page.get_by_role("button", name=re.compile("^export data$", re.I)).or_(custom).first.wait_for()
        if not custom.is_visible():
            page.get_by_role("button", name=re.compile("^export data$", re.I)).click()
    custom.click()
    if not custom.is_checked():
        raise ExportError("ClaudeDateControls")
    fields = page.get_by_role("spinbutton")
    fields.nth(5).wait_for()
    if fields.count() != 6:
        raise ExportError("ClaudeDateControls")
    expected = []
    for i in range(6):
        field = fields.nth(i)
        label = field.get_attribute("data-type") or field.get_attribute("aria-label") or ""
        unit = label.lower().split(",")[0].strip()
        if unit not in ("day","month","year"):
            raise ExportError("ClaudeDateControls")
        target = day + timedelta(days=i//3)
        value = getattr(target, unit)
        expected.append((unit,value))
        field.click()
        field.press_sequentially(f"{value:02d}")
        field.press("Tab")
    for start in (0,3):
        if len({u for u,v in expected[start:start+3]}) != 3:
            raise ExportError("ClaudeDateControls")
    for i, (_,value) in enumerate(expected):
        if fields.nth(i).get_attribute("aria-valuenow") != str(value):
            raise ExportError("ClaudeDateMismatch")


def request_marker(mail, cfg, pending):
    marker = dict(since=int(time.time()), next=int(mail.response("UIDNEXT")[1][0]),
                  validity=int(mail.response("UIDVALIDITY")[1][0]), account=cfg["account_uuid"])
    # A lost click acknowledgement must not submit a second export on restart.
    with pending.open("x") as stream:
        json.dump(marker, stream)
    return marker


def request_export(page, day, mail, cfg, pending):
    from playwright.sync_api import TimeoutError as BrowserTimeout
    page.goto(SETTINGS, wait_until="domcontentloaded")
    if urlsplit(page.url).netloc != "claude.ai" or "/login" in page.url:
        raise ExportError("ClaudeSignInRequired")
    set_range(page, day)
    button = page.get_by_role("button", name=re.compile("^export$", re.I))
    button.wait_for()
    if not page.url.startswith("https://claude.ai/"):
        raise ExportError("ClaudeSignInRequired")
    marker = request_marker(mail,cfg,pending)
    button.click()
    send = page.get_by_role("button", name=re.compile("^send code$", re.I))
    try:
        send.wait_for(timeout=10000)
    except BrowserTimeout:
        return marker
    if not cfg.get("export_code_subject"):
        raise ExportError("ClaudeVerificationRequired")
    send.click()
    code = wait_mail(mail, cfg, marker, "code", 120)
    field = page.get_by_role("textbox", name="Confirmation code", exact=True)
    if not page.url.startswith("https://claude.ai/"):
        raise ExportError("ClaudeSignInRequired")
    field.fill(code)
    page.get_by_role("button", name=re.compile("^continue$", re.I)).click()
    return marker


def save_download(page, link, path):
    from playwright.sync_api import Error
    if not download_link(link):
        raise ExportError("ClaudeDownloadOrigin")
    with page.expect_download(timeout=60000) as event:
        try:
            page.goto(link, wait_until="commit", timeout=45000)
        except Error as exc:
            if "Download is starting" not in str(exc) and "ERR_ABORTED" not in str(exc):
                raise
    temp = path.with_suffix(".part")
    event.value.save_as(temp)
    temp.replace(path)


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

    visit(json.loads(path.read_bytes()))
    if not 1 <= len(links) <= 32:
        raise ExportError("ClaudeInvalidManifest")
    return [(path.with_suffix(f".{i}.zip"), link) for i,link in enumerate(links)]


def enrolled(root=ROOT):
    directory = root/"ai-profile"
    if not all((directory/name).is_file() for name in ("Local State","Default/Preferences")):
        raise ExportError("ClaudeProfileUnavailable")
    return directory


def browser_context(playwright, root):
    return playwright.chromium.launch_persistent_context(
        str(enrolled(root)), channel="chrome", headless=True,
        args=["--profile-directory=Default"],
        ignore_default_args=["--use-mock-keychain","--password-store=basic"],
        timezone_id="Pacific/Auckland", locale="en-NZ", accept_downloads=True)


def export_link(page, day, cfg, pending, request):
    with mailbox(cfg) as mail:
        if pending.exists():
            marker = json.loads(pending.read_text())
            if (marker["account"] != cfg["account_uuid"] or
                    marker["validity"] != int(mail.response("UIDVALIDITY")[1][0])):
                raise ExportError("ClaudeRequestMismatch")
        elif request is None:
            raise ExportError("ClaudeRequestMismatch")
        else:
            marker = request(page, day, mail, cfg, pending)
        return wait_mail(mail, cfg, marker, "link", 180)


def request_download(page, day, cfg, pending, archive):
    link = export_link(page,day,cfg,pending,request_export)
    save_download(page,link,archive)


def fetch(root, day, cfg, pending, archive):
    if cfg.get("automation_permitted") is not True:
        raise ExportError("ClaudeAutomationPermissionRequired")
    if cfg["sender"] != CLAUDE_MAIL and not re.fullmatch(r"[\w.+-]+@(?:anthropic\.com|claude\.ai)", cfg["sender"]):
        raise ExportError("ClaudeMailSender")
    link = None
    if not archive.exists() and pending.exists():
        link = export_link(None,day,cfg,pending,None)
    if MAC:
        import claude_mac
        with claude_mac.task_window() as (window, _):
            if not archive.exists():
                link = link or export_link(window,day,cfg,pending,claude_mac.request)
                claude_mac.save_download(window,link,archive)
            for part, link in parts(archive):
                if not part.exists():
                    claude_mac.save_download(window, link, part)
        return
    from playwright.sync_api import sync_playwright
    with sync_playwright() as pw:
        context = browser_context(pw, root)
        try:
            page = context.pages[0]
            if link:
                save_download(page,link,archive)
            elif not archive.exists():
                request_download(page, day, cfg, pending, archive)
            for part, link in parts(archive):
                if not part.exists():
                    save_download(page, link, part)
        finally:
            context.close()


def deliver(root, day, cfg, writer):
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
        return receipt["count"]
    if not archive.exists() or any(not part.exists() for part,_ in parts(archive)):
        fetch(root, target, cfg, pending, archive)
    chats = []
    for part,_ in parts(archive):
        if not is_zipfile(part):
            raise ExportError("ClaudeInvalidArchive")
        batch = read_chats(part)
        if not isinstance(batch, list):
            raise ExportError("ClaudeInvalidArchive")
        chats.extend(batch)
    summary, items = review_items(chats, target, cfg["account_uuid"])
    if not items:
        raise ExportError("ClaudeNoVerifiedTurns")
    result = neon_row(writer.client, writer.key,
        "select collector.claude_export($1::date,$2::jsonb,$3::integer) as n",
        [day, json.dumps(items), summary["archive_issues"]])
    if result["n"] is None or int(result["n"]) != len(items):
        raise ExportError("ClaudeReviewRetained")
    temp = done.with_suffix(".tmp")
    temp.write_text(json.dumps(dict(account=cfg["account_uuid"], count=len(items))))
    os.replace(temp, done)
    cleanup(archive)
    return len(items)


def cleanup(archive):
    if archive.exists():
        for part,_ in parts(archive):
            if part != archive:
                part.unlink(missing_ok=True)
        archive.unlink()
    archive.with_suffix(".pending").unlink(missing_ok=True)
