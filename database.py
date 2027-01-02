"""Call one database function over HTTPS. The key decides where the call goes.

`https://ROLE:TOKEN@HOST` is PostgREST on our own server. `postgresql://...neon.tech/...` is Neon's SQL endpoint.
Only the standard library is used, because chatlog.py runs on machines with nothing else installed.
"""
import json
from urllib.parse import urlsplit


def request(key, function, args):
    """The URL, headers and body of a POST that calls schema.function with named arguments."""
    url = urlsplit(key)
    if url.scheme == "https":
        schema, name = function.split(".")
        return (f"https://{url.netloc.rpartition('@')[2]}/rpc/{name}",
                {"Authorization": "Bearer " + url.password, "Content-Profile": schema}, args)
    if not (url.hostname or "").endswith(".neon.tech"):
        raise ValueError("Unexpected destination")
    names = ",".join(f"{name}=>${i}" for i, name in enumerate(args, 1))
    values = [v if isinstance(v, str) else json.dumps(v, allow_nan=False) for v in args.values()]
    return ("https://api." + url.hostname.split(".", 1)[1] + "/sql", {"Neon-Connection-String": key},
            {"query": f"select {function}({names}) as r", "params": values})


def answer(key, body):
    """What the function returned. PostgREST sends it as the whole body, which is empty for void."""
    value = json.loads(body) if body else None
    return value["rows"][0]["r"] if value and not key.startswith("https:") else value
