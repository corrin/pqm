"""Timeline and events reconstruction. The planner consumes the three returned products."""
from collections import Counter
from datetime import datetime
from zoneinfo import ZoneInfo

NZ = ZoneInfo("Pacific/Auckland")


def reconstruct(facts, allocations, blocks):
    events = sorted(facts["events"], key=lambda e: datetime.fromisoformat(e["at"]))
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
        if block.get("place"):
            item["place"] = block["place"]["name"]
        if block["kind"] == "computer":
            item["activity"] = "Unresolved"
            for span in estimates:
                if datetime.fromisoformat(span["start"]) <= start < datetime.fromisoformat(span["end"]):
                    item["activity"] = span["activity"]
                    break
        clock.append(item)
    for span in estimates:
        if span.get("outcome"):
            lead = dict(description=span["outcome"], evidence=span["evidence"])
            if lead not in done:
                done.append(lead)
    for event in events:
        kind = event["event"]
        stamp = datetime.fromisoformat(event["at"])
        at = stamp.astimezone(NZ).replace(tzinfo=None).isoformat()
        label = event.get("subject")
        if kind in ("prompt", "visit") and not label:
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
    untimed = []
    for item in facts["review_topics"]:
        link = dict(evidence=item["id"], source=item["provider"], conversation=item["source_id"])
        if "sent_at" not in item:
            untimed.append(dict(activity=item["topic"], **link))
        for field, leads in (("possible_done", done), ("possible_new", new)):
            if field in item:
                leads.append(dict(description=item[field], **link))
    return dict(timeline=dict(clock=clock, highlights=highlights,
                              untimed=untimed, missing_subjects=dict(missing)),
                possible_done=done, possible_new=new)
