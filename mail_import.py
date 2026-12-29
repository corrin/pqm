"""Import Gmail connector message headers and native snippets by account and message ID."""
import json
from itertools import batched
from urllib.parse import urlsplit

import httpx

from collector import HOST, neon_row
from pqm_runtime import config
from source_text import wording


def email_batch(rows):
    result = []
    for row in rows:
        data = {k:row[k] for k in ("account","id","thread_id","email_ts","from_","to","cc","sent")}
        for key in ("subject","snippet"):
            checked = wording(row[key])
            if "withheld" in checked:
                data["withheld"] = checked["withheld"]
            else:
                data[key] = checked.get("body")
        result.append(data)
    return result


def upload(rows):
    key = config()["key"]
    url = urlsplit(key)
    if (url.hostname,url.username,url.path)!=(HOST,"chat_writer","/neondb"):
        raise ValueError("Unexpected destination")
    total = 0
    with httpx.Client(timeout=60,trust_env=False) as client:
        for batch in batched(rows, 100):
            result = neon_row(client, key, "select activity.email_batch($1::jsonb) as n",
                              [json.dumps(email_batch(batch))])
            total += int(result["n"])
    return total
