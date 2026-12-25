"""Dedicated local Chrome sign-in for the PQM Messenger listener."""
import os
import sys
from pathlib import Path
from time import monotonic
from urllib.parse import urlsplit

ROOT = Path.home()/".pqm-activity"
PROFILE = ROOT/"facebook-profile"


def messenger_open(pages):
    for page in pages:
        url = urlsplit(page.url)
        if (url.scheme == "https" and url.hostname in {"www.facebook.com","facebook.com"}
                and url.path.split("/")[1:2] == ["messages"]):
            return True
    return False


def session(interactive=False):
    from playwright.sync_api import sync_playwright
    with sync_playwright() as pw:
        browser = pw.chromium.launch_persistent_context(
            PROFILE, channel="chrome", headless=not interactive,
            ignore_default_args=["--use-mock-keychain", "--password-store=basic"])
        try:
            page = browser.pages[0]
            page.goto("https://www.facebook.com/messages/", wait_until="domcontentloaded")
            deadline = monotonic() + (1800 if interactive else 20)
            while monotonic() < deadline:
                values = {c["name"]: c["value"] for c in browser.cookies("https://www.facebook.com/")
                          if c["name"] in ("c_user","xs","fr","datr","sb")}
                if all(values.get(k) for k in ("c_user","xs","fr","datr")) and messenger_open(browser.pages):
                    owner = ROOT/"facebook-owner"
                    if interactive and not owner.exists():
                        with owner.open("x") as f:
                            f.write(values["c_user"])
                    if owner.read_text().strip() != values["c_user"]:
                        raise PermissionError("Wrong account")
                    return values["c_user"], "; ".join(f"{k}={v}" for k,v in values.items())
                if not browser.pages:
                    break
                browser.pages[0].wait_for_timeout(2000)
            raise PermissionError("Sign in required")
        finally:
            browser.close()


if __name__ == "__main__":
    os.umask(0o077)
    try:
        session("--login" in sys.argv)
        print("Signed in")
    except Exception as exc:
        print(type(exc).__name__)
        sys.exit(1)
