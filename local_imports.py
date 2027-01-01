"""Import Discord exports and, on macOS, linked WhatsApp Desktop messages."""
import csv
import json
import os
import sqlite3
from contextlib import closing, nullcontext
from datetime import UTC, datetime, timedelta
from io import TextIOWrapper
from itertools import batched
from pathlib import Path
from zipfile import ZipFile

import httpx

import mac_apps
from activity import send
from source_text import wording
from collector import APPLE, MAC, ROOT, START, Writer
from pqm_runtime import config

WHATSAPP = Path.home()/"Library/Group Containers/group.net.whatsapp.WhatsApp.shared/ChatStorage.sqlite"


class WhatsAppDatabaseMissing(FileNotFoundError):
    pass


class DiscordExportMissing(FileNotFoundError):
    pass


def whatsapp(path, start, end):
    if not path.is_file():
        raise WhatsAppDatabaseMissing
    with closing(sqlite3.connect(path.as_uri()+"?mode=ro",uri=True)) as db:
        db.execute("pragma query_only=on")
        query = """
          select m.ZSTANZAID,m.ZMESSAGEDATE,c.ZCONTACTJID,c.ZPARTNERNAME,
                 m.ZISFROMME,case when c.ZCONTACTJID like '%@g.us' then g.ZMEMBERJID else m.ZFROMJID end,m.ZTEXT
          from ZWAMESSAGE m join ZWACHATSESSION c on c.Z_PK=m.ZCHATSESSION
          left join ZWAGROUPMEMBER g on g.Z_PK=m.ZGROUPMEMBER
          where m.ZMESSAGEDATE>=? and m.ZMESSAGEDATE<?
            and m.ZMESSAGETYPE in (0,1,2,3,5,7,8,11,15)
          order by m.ZMESSAGEDATE
        """
        for mid, sec, chat, name, mine, sender, body in db.execute(
                query,((start-APPLE).total_seconds(),(end-APPLE).total_seconds())):
            if not mid or not chat or mine not in (0,1):
                raise ValueError("Incomplete WhatsApp identifiers")
            group = chat.endswith("@g.us")
            if not group and not chat.endswith(("@s.whatsapp.net","@lid")):
                continue
            yield dict(app="whatsapp",message_id=mid,account_id="default",
                       chat_id=chat,chat=name,at=(APPLE+timedelta(seconds=sec)).isoformat(),
                       from_me=bool(mine),is_group=group,chars=len(body) if body is not None else None, **wording(body),
                       person_id=sender,
                       person=name if not mine and not group else None)


def discord(path, start, end):
    with ZipFile(path) as z:
        paths = {k.lower():k for k in z.namelist()}
        def load(name):
            return json.loads(z.read(paths[name]))
        account = load("account/user.json")
        owner = str(account["id"])
        if not owner.isdecimal():
            raise ValueError("Discord owner")
        found = False
        for name, actual in paths.items():
            if not name.startswith("messages/") or not name.endswith(("/messages.json","/messages.csv")):
                continue
            found = True
            channel = load(name.rsplit("/",1)[0]+"/channel.json")
            chat = str(channel["id"])
            if not chat.isdecimal():
                raise ValueError("Discord channel")
            with z.open(actual) as infile:
                data = TextIOWrapper(infile,encoding="utf-8-sig",newline="")
                rows = csv.DictReader(data) if name.endswith(".csv") else json.load(data)
                for row in rows:
                    fields = {k.lower():v for k,v in row.items()}
                    mid = str(fields["id"])
                    # Discord snowflakes encode UTC milliseconds since 2015 in the high bits.
                    at = datetime(2015,1,1,tzinfo=UTC)+timedelta(milliseconds=int(mid)>>22)
                    if not start <= at < end:
                        continue
                    body = fields.get("contents")
                    yield dict(app="discord",account_id=owner,message_id=mid,chat_id=chat,
                               chat=channel.get("name"),person_id=owner,person=account.get("username"),
                               from_me=True,at=at.isoformat(),chars=len(body) if isinstance(body,str) else None, **wording(body),
                               is_group=channel.get("type")!=1 if isinstance(channel.get("type"),int) else None)
        if not found:
            raise ValueError("No Discord message folders")


def ingest(client, cfg, rows):
    count = 0
    for batch in batched(rows, 500):
        send(client,cfg,"messages",batch)
        count += len(batch)
    return count


def main():
    os.umask(0o077)
    cfg = config()
    now = datetime.now(UTC)
    failed = False
    with httpx.Client(timeout=60,trust_env=False) as client:
        writer = Writer(client)
        sources = [("discord","Discord sent message export",discord,ROOT/"discord.zip")]
        if MAC:
            sources.insert(0,("whatsapp","WhatsApp Desktop",whatsapp,WHATSAPP))
        for key,label,source,path in sources:
            checkpoint = ROOT/(key+"-content.checked")
            start = START
            end = now
            count = 0
            error = None
            try:
                if key=="discord":
                    if not path.is_file():
                        raise DiscordExportMissing
                    stamp = str(path.stat().st_mtime_ns)
                    if checkpoint.exists() and checkpoint.read_text()==stamp:
                        continue
                    end = min(now,datetime.fromtimestamp(path.stat().st_mtime,UTC))
                else:
                    stamp = now.isoformat()
                    if checkpoint.exists() and now.astimezone().hour != 5:
                        start = max(START,datetime.fromisoformat(checkpoint.read_text())-timedelta(days=4))
                # The first import of each day opens WhatsApp to sync.
                sync = (key=="whatsapp" and not (checkpoint.exists() and
                        datetime.fromisoformat(checkpoint.read_text()).astimezone().date() == now.astimezone().date()))
                with mac_apps.whatsapp_synced() if sync else nullcontext():
                    count = ingest(client,cfg,source(path,start,end))
            except Exception as exc:
                failed = True
                error = type(exc).__name__
            print(now.isoformat(),key,count,error or "ok",flush=True)
            try:
                writer.send(key,label,"scan",[start.isoformat(),end.isoformat(),count,error])
                if not error:
                    tmp = checkpoint.with_suffix(".tmp")
                    tmp.write_text(stamp)
                    tmp.replace(checkpoint)
            except Exception as exc:
                print(key,type(exc).__name__,flush=True)
                failed = True
    return int(failed)


if __name__ == "__main__":
    raise SystemExit(main())
