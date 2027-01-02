"""Import Gmail connector message headers and native snippets by account and message ID."""
from itertools import batched

import httpx

from collector import call, enrolled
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
    key = enrolled(config()["key"])
    total = 0
    with httpx.Client(timeout=60,trust_env=False) as client:
        for batch in batched(rows, 100):
            total += int(call(client, key, "activity.email_batch", dict(batch=email_batch(batch))))
    return total
