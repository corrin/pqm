"""Timeline and events reconstruction. The planner consumes the three returned products."""
from bisect import bisect_left
from collections import Counter
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from assign import applies_to_block

NZ = ZoneInfo("Pacific/Auckland")


def describe_events(events):
    if not events:
        return "No events recorded"
    counts = Counter()
    examples = {}
    priority = {}
    for e in events:
        if e.get("automated"):
            continue
        app, kind = e["app"], e["event"]
        app = {"signal":"Signal","imessage":"iMessage","sms":"SMS","codex":"Codex",
               "claude-code":"Claude Code","facebook":"Messenger"}.get(app,app)
        name = e.get("conversation") or e.get("contact")
        if kind == "visit":
            label = e["site"]
        elif kind == "sample":
            label = f'{e["application"]} foreground sample'
        elif kind in ("sent","received"):
            direction = "to" if kind=="sent" else "from"
            label = f"{app} {kind}" + (f" {direction} {name}" if name else "")
        elif kind in ("incoming call","outgoing call"):
            duration = f' ({round(e["seconds"])}s)' if e.get("answered") and e.get("seconds") else ""
            direction = "from" if kind=="incoming call" else "to"
            label = kind + (f" {direction} {name}" if name else "") + duration
        else:
            label = " ".join(filter(None,[app,kind,e.get("device"),e.get("place"),e.get("state")]))
        counts[label] += 1
        priority[label] = 2 if kind in ("position","sample") else int(kind=="visit")
        if e.get("context"):
            examples[label] = e["context"]
        if e.get("subject"):
            examples[label] = e["subject"]
    parts = []
    for label in sorted(counts,key=lambda k:(priority[k],-counts[k])):
        n = counts[label]
        part = f"{n} × {label}" if n>1 else label
        if label in examples:
            prefix = "e.g. " if n>1 else ""
            part += f" ({prefix}{examples[label]})"
        parts.append(part)
    return " · ".join(parts) if parts else "Only automated events recorded"


def contextualize(events, reconciliation):
    if reconciliation["findings"] is None:
        raise ValueError("Review Neon evidence with public.review_day before building the day")
    indexed = {tuple(event["id"]):event for event in events}
    for event in events:
        if event["id"][0] == "prompt":
            stamp = datetime.fromisoformat(event["at"])
            for session in reconciliation["sessions"]:
                if session["id"]==event["id"][1] and datetime.fromisoformat(session["first_at"])<=stamp<=datetime.fromisoformat(session["last_at"]):
                    event["context"] = session["activity"]
    for note in reconciliation["findings"]:
        if note.get("automated"):
            for key in note["evidence"]:
                if tuple(key) in indexed:
                    indexed[tuple(key)]["automated"] = True
        elif tuple(note["evidence"][0]) in indexed:
            indexed[tuple(note["evidence"][0])]["subject"] = note["activity"]


def reconstruct(facts, allocations, blocks):
    events = sorted(facts["events"], key=lambda e: datetime.fromisoformat(e["at"]))
    stamps = [datetime.fromisoformat(e["at"]).astimezone(NZ).replace(tzinfo=None) for e in events]
    clock = []
    highlights = []
    done, new = [], []
    missing = Counter()
    seen = {}
    estimates = facts["reconciliation"]["intervals"]
    for row in allocations:
        start = datetime.fromisoformat(row["start"])
        block = next(b for b in blocks if datetime.fromisoformat(b["start"]) <= start < datetime.fromisoformat(b["end"]))
        item = {k: row[k] for k in ("start", "minutes", "status", "todoist_id", "by") if row.get(k) is not None}
        item["activity"] = block["kind"]
        if row["status"] == "unknown":
            end = start + timedelta(minutes=row["minutes"])
            observed = events[bisect_left(stamps,start):bisect_left(stamps,end)]
            item["event_count"] = len(observed)
            item["observed"] = describe_events(observed)
        if block.get("place"):
            item["place"] = block["place"]["name"]
        if block["kind"] in ("computer", "at home"):
            if block["kind"] == "computer":
                item["activity"] = "Unresolved"
            for span in estimates:
                if not applies_to_block(block, span):
                    continue
                if datetime.fromisoformat(span["start"]) <= start < datetime.fromisoformat(span["end"]):
                    item["activity"] = span["activity"]
                    if "context" in span.get("sources", []):
                        item["estimate"] = "context"
                    break
        clock.append(item)
    untimed, linked = [], set()
    for note in facts["reconciliation"]["findings"]:
        linked.update(tuple(key) for key in note["evidence"])
        if note.get("automated"):
            continue
        link = dict(evidence=note["evidence"], source=" + ".join(note["sources"]))
        if note["at"] is None:
            untimed.append(dict(activity=note["activity"], **link))
        else:
            at = datetime.fromisoformat(note["at"]).astimezone(NZ).replace(tzinfo=None).isoformat()
            highlights.append(dict(at=at,activity=note["activity"],kind="finding",**link))
        for field, leads in (("possible_done", done), ("possible_new", new)):
            if field in note:
                leads.append(dict(description=note[field], **link))
    for topic in facts["review_topics"]:
        if not topic.get("sent_at") and topic.get("topic") and tuple(topic["id"]) not in linked:
            untimed.append(dict(activity=topic["topic"], source=topic["provider"], evidence=[topic["id"]]))
    for event in events:
        if event.get("automated") or tuple(event["id"]) in linked:
            continue
        kind = event["event"]
        stamp = datetime.fromisoformat(event["at"])
        at = stamp.astimezone(NZ).replace(tzinfo=None).isoformat()
        label = event.get("subject")
        if kind in ("prompt", "visit") and not label and not event.get("context"):
            missing[event["app"]] += 1
        if kind in ("sent", "received", "incoming call", "outgoing call", "cooking", "workout", "brushing"):
            label = " · ".join(str(event[k]) for k in ("event", "contact", "conversation", "device", "sport")
                               if event.get(k))
        if label:
            group = (kind == "visit" and event.get("page_id")) or (kind in ("sent","received") and event.get("conversation_id"))
            if group:
                key = (kind, tuple(group[:2])) if kind=="visit" else (kind, tuple(group))
                if key in seen and (stamp-seen[key][0]).total_seconds() <= (900 if kind=="visit" else 300):
                    previous = seen[key][1]
                    previous["count"] = previous.get("count",1)+1
                    previous["last_at"] = at
                    previous["last_evidence"] = event["id"]
                    if kind=="visit":
                        subjects = previous["subjects"]
                        if all(x["page_id"]!=group for x in subjects):
                            subjects.append(dict(page_id=group,activity=label,at=at))
                    continue
            item = dict(at=at, activity=label, source=event["app"], kind=kind, evidence=event["id"])
            if group:
                seen[key] = stamp,item
            if kind=="visit":
                item["subjects"] = [dict(page_id=group,activity=label,at=at)]
            if event.get("end_at"):
                item["end_at"] = datetime.fromisoformat(event["end_at"]).astimezone(NZ).replace(tzinfo=None).isoformat()
            for field in ("answered", "conversation_id"):
                if field in event:
                    item[field] = event[field]
            if kind in ("workout", "brushing") or event.get("answered"):
                item["seconds"] = event.get("seconds")
            highlights.append(item)
    for item in highlights:
        if item["kind"]=="visit":
            subjects = item.pop("subjects")
            item.pop("conversation_id",None)
            item["pages"] = len(subjects)
            # One example per three-minute slice keeps bursts of redirects from
            # displacing quieter parts of a browsing window.
            examples = {}
            for subject in subjects:
                offset = datetime.fromisoformat(subject["at"])-datetime.fromisoformat(item["at"])
                examples.setdefault(int(offset.total_seconds()//180),subject)
            item["examples"] = list(examples.values())
            item["activity"] = " · ".join(x["activity"] for x in examples.values())
    highlights.sort(key=lambda item:item["at"])
    return dict(timeline=dict(clock=clock, highlights=highlights,
                              untimed=untimed, missing_subjects=dict(missing)),
                possible_done=done, possible_new=new)
