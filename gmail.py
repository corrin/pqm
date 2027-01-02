"""Collect new Gmail message headers and snippets from each enrolled Google account."""
import html
import json
from datetime import UTC, datetime, timedelta
from email.utils import getaddresses

from collector import START
from google_people import connect
from mail_import import upload
from pqm_runtime import ROOT, log_failure, private_text, save_private

API = "https://gmail.googleapis.com/gmail/v1/users/me/messages"
# Late arrivals and messages moved out of spam still appear when this much is listed again.
OVERLAP = timedelta(hours=48)


def fetch(client, url, **params):
    return client.get(url,params=params).raise_for_status().json()


def account_id(client):
    return fetch(client,"https://openidconnect.googleapis.com/v1/userinfo")["sub"]


def listed(client, start):
    """IDs since start, without drafts. Gmail leaves spam and trash out by default."""
    params = dict(q=f"after:{int(start.timestamp())} -in:drafts",maxResults=500)
    while True:
        page = fetch(client,API,**params)
        for item in page.get("messages",[]):
            yield item["id"]
        if "nextPageToken" not in page:
            return
        params["pageToken"] = page["nextPageToken"]


def message(client, account, key):
    item = fetch(client,f"{API}/{key}",format="metadata",metadataHeaders=["From","To","Cc","Subject"])
    headers = {}
    for h in item["payload"].get("headers",[]):
        headers.setdefault(h["name"].lower(),[]).append(h["value"])
    def people(name):
        return [address for _,address in getaddresses(headers.get(name,[])) if address]
    return dict(account=account,id=item["id"],thread_id=item["threadId"],
                email_ts=datetime.fromtimestamp(int(item["internalDate"])/1000,UTC).isoformat(),
                from_=(people("from") or [""])[0],to=people("to"),cc=people("cc"),
                sent="SENT" in item.get("labelIds",[]),subject=headers.get("subject",[""])[0],
                snippet=html.unescape(item.get("snippet","")))


def sync(client, end, path, store=upload):
    account = account_id(client)
    state = json.loads(private_text(path)) if path.exists() else dict(account=account,through=None,seen=[])
    if state["account"] != account:
        raise PermissionError("WrongAccount")
    start = max(START,datetime.fromisoformat(state["through"])-OVERLAP) if state["through"] else START
    found = list(dict.fromkeys(listed(client,start)))
    seen = set(state["seen"])
    rows = [message(client,account,key) for key in found if key not in seen]
    store(rows)
    save_private(path,dict(account=account,through=end.isoformat(),seen=found))
    return start, len(rows)


def collect(writer, accounts, end):
    """The first account uses the Google Contacts grant. One report covers them all, so one failure shows as Gmail failing."""
    starts, total, errors = [], 0, []
    for number, account in enumerate(accounts,1):
        extra = number > 1
        path = ROOT/(f"gmail-sync-{account}.json" if extra else "gmail-sync.json")
        try:
            with connect(account,mail_only=extra) as people:
                start, count = sync(people.client,end,path)
            starts.append(start)
            total += count
            print("Gmail mailbox",number,count,"ok",flush=True)
        except Exception as exc:
            errors.append(log_failure(f"gmail mailbox {number}",exc))
    writer.send("gmail","Gmail","scan",[min(starts,default=START).isoformat(),end.isoformat(),total,errors[0] if errors else None])
    if errors:
        raise RuntimeError("Gmail mailbox failed")


def authorize(account):
    """Ask Google in Chrome for read-only mail access to one extra mailbox."""
    with connect(account,authorize=True,mail_only=True):
        print("Saved",flush=True)
