"""Write a private offline timeline from NZ day_input events."""
import json
from pathlib import Path


def render(events, target):
    data = json.dumps(events, ensure_ascii=True, separators=(",", ":"), allow_nan=False).replace("<", "\\u003c")
    template = Path(__file__).with_name("daily_report.html").read_text(encoding="utf8")
    tmp = target.with_suffix(".tmp")
    tmp.write_text(template.replace("/*EVENT_DATA*/", data),encoding="utf8")
    tmp.replace(target)
