"""Deliver queued Messenger events without opening a browser."""
import json
import sqlite3
from contextlib import closing
from datetime import UTC, datetime

import httpx

from activity import send
from collector import ROOT, Writer
from pqm_runtime import config


def flush(db, client, cfg):
    n = 0
    while batch := db.execute("select rowid,payload from pending order by rowid limit 500").fetchall():
        send(client,cfg,"messages",[json.loads(row[1]) for row in batch])
        with db:
            db.executemany("delete from pending where rowid=?",[(row[0],) for row in batch])
        n += len(batch)
    return n


def main():
    queue = ROOT/"facebook-pending.db"
    if not queue.is_file():
        return 0
    with closing(sqlite3.connect(queue)) as db, httpx.Client(timeout=45,trust_env=False) as client:
        count = flush(db,client,config())
        Writer(client).send("facebook","Messenger","scan",
                            [None,datetime.now(UTC).isoformat(),count,"NoLiveFeed"])
    return 0
