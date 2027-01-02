"""Collect new Gmail message headers and snippets through the enrolled Google account."""
import html
import json
from datetime import UTC, datetime, timedelta
from email.utils import getaddresses

from collector import START
from google_people import connect
from mail_import import upload
from pqm_runtime import ROOT, private_text, save_private

API = "https://gmail.googleapis.com/gmail/v1/users/me/messages"
STATE = ROOT/"gmail-sync.json"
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


def sync(client, end, store=upload):
    account = account_id(client)
    state = json.loads(private_text(STATE)) if STATE.exists() else dict(account=account,through=None,seen=[])
    if state["account"] != account:
        raise PermissionError("WrongAccount")
    start = max(START,datetime.fromisoformat(state["through"])-OVERLAP) if state["through"] else START
    found = list(dict.fromkeys(listed(client,start)))
    seen = set(state["seen"])
    rows = [message(client,account,key) for key in found if key not in seen]
    store(rows)
    save_private(STATE,dict(account=account,through=end.isoformat(),seen=found))
    return start, len(rows)


def collect(writer, account, end):
    error, start, count = None, START, 0
    try:
        with connect(account) as people:
            start, count = sync(people.client,end)
    except Exception as exc:
        error = type(exc).__name__
        raise
    finally:
        print("Gmail",count,error or "ok",flush=True)
        writer.send("gmail","Gmail","scan",[start.isoformat(),end.isoformat(),count,error])
