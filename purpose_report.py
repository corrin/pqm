"""Render the NZ day's interpreted activity in a private, offline file."""
from collections import Counter, defaultdict
from datetime import datetime
from html import escape
import json
from pathlib import Path
from zoneinfo import ZoneInfo

from assign import portions
from reconstruct import describe_events


def evidence_panel(rows, allocations, events, topics):
    nz = ZoneInfo("Pacific/Auckland")
    periods = []
    for (a, z, label, p), r in zip(rows, allocations, strict=True):
        status = r["status"]
        if status == "unknown" and periods and periods[-1]["status"] == status and periods[-1]["end"] == a:
            periods[-1]["end"] = z
            periods[-1]["label"] = "Unresolved"
        else:
            periods.append(dict(start=a, end=z, status=status, label=p["activity"] if p else label,
                                category=label if p else None, events=[]))
    periods.insert(0,dict(start=None,end=periods[0]["start"],status="outside",label="Before waking",events=[]))
    periods.append(dict(start=periods[-1]["end"],end=None,status="outside",label="After bedtime",events=[]))
    index = 0
    for event in sorted(events, key=lambda e:datetime.fromisoformat(e["at"])):
        stamp = datetime.fromisoformat(event["at"]).astimezone(nz).replace(tzinfo=None)
        while periods[index]["end"] is not None and stamp >= periods[index]["end"]:
            index += 1
        periods[index]["events"].append([stamp.strftime("%H:%M:%S"),event])
    for period in periods:
        if period["status"] == "unknown":
            period["observed"] = describe_events([e for _,e in period["events"]])
        a,z = period["start"],period["end"]
        period["seconds"] = (z-a).total_seconds() if a and z else 0
        period["start"] = a.strftime("%H:%M:%S") if a else "00:00:00"
        period["end"] = z.strftime("%H:%M:%S") if z else "24:00:00"
    data = json.dumps(dict(periods=periods,topics=topics),ensure_ascii=True,separators=(",",":"),
                      allow_nan=False).replace("<","\\u003c")
    template = Path(__file__).with_name("evidence.html").read_text(encoding="utf8")
    return template.replace("/*DATA*/",data)


def render_purposes(day, blocks, spans, topics, allocations, events, products, target):
    totals = Counter()
    rows = []
    seen = set()
    for b in blocks:
        begin, finish = (datetime.fromisoformat(b[k]) for k in ('start','end'))
        if b['kind'] not in ('computer', 'at home'):
            label = b['kind']
            if b.get('place'):
                label += ' / ' + b['place']['name']
            rows.append((begin, finish, label, None))
            continue
        for a, z, p in portions(b, spans):
            gap = "at home" if b["kind"] == "at home" else "Unresolved"
            rows.append((a, z, p['allocation'] if p else gap, p))
            if p and p["ref"] is not None:
                totals[p['allocation']] += (z-a).total_seconds()/60

    available = sum((datetime.fromisoformat(b['end'])-datetime.fromisoformat(b['start'])).total_seconds()/60
                    for b in blocks if b['kind'] not in ('getting up','dinner'))
    accounting = Counter()
    for row in allocations:
        accounting[row["status"]] += row["minutes"]
    estimated = accounting["assigned"] + accounting["classified"]
    html = ["""<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none';style-src 'unsafe-inline';script-src 'unsafe-inline'">
<title>PQM · Purpose review</title><style>
body{max-width:960px;margin:3rem auto;padding:0 1rem;background:#f7f7f0;color:#193d3c;font:16px/1.5 system-ui}
h1{font:38px Georgia}h2{font-size:18px}article,aside{padding:12px;background:white;border-bottom:1px solid #dde2db}
article{display:grid;grid-template-columns:175px auto;gap:10px}small,time{color:#46685f}
summary{cursor:pointer}strong{color:#116553}.gap{background:transparent;color:#61736c}
section{display:flex;gap:10px;flex-wrap:wrap}aside{border-top:3px solid #468475}
@media(max-width:580px){article{display:block}}</style>""",
        f'<small>PQM &nbsp; / &nbsp; PACIFIC AUCKLAND</small><h1>{escape(day)} · What the day was for</h1>',
        '<p>Estimates use prompts in the same activity up to 15 minutes apart. '
        'At a session switch, at most two minutes leading up to the switch count if the original activity resumes within that window of 15 minutes. '
        'For browser estimates two visits to one chat must overlap foreground browser use. Shared time counts once. '
        'Only verified goal links count towards targets. Outcomes are leads for review.</p>',
        f'<p><strong>{estimated:.1f} of {available:.1f} minutes</strong> identified across the day, excluding getting up and dinner.</p>',
        '<section>']
    for key, name in (('assigned','Credited to goals'), ('classified','Purpose known, unlinked'),
                      ('unknown','Unresolved'), ('outside','Outside planning')):
        html.append(f'<aside>{name}<br><strong>{accounting[key]:.1f} min</strong></aside>')
    html.append('</section>')
    html.append('<h2>Reconstruction for planning</h2>')
    highlights = products["timeline"]["highlights"]
    html.append(f'<details><summary>{len(highlights)} highlights · expand for Auckland times</summary>')
    for item in highlights:
        time = item["at"][11:19]
        note = item["activity"]
        if item["kind"] == "visit":
            note = f'{item["pages"]} pages · examples include {note}'
        if item["kind"] == "brushing" and item.get("seconds") is not None:
            note = f'Brushing teeth · {round(item["seconds"])} s active'
        html.append(f'<article><time>{escape(time)} · {escape(item["source"])}</time><span>{escape(note)}</span></article>')
    html.append('</details>')
    html.append('<details><summary>Findings without a verified time</summary><ul>')
    html.extend(f'<li>{escape(note["activity"])}</li>' for note in products["timeline"]["untimed"])
    html.append('</ul></details>')
    for name,key in (("Possible completions","possible_done"),("Possible additions","possible_new")):
        html.append(f'<details><summary>{name} · {len(products[key])} leads</summary><ul>')
        html.extend(f'<li>{escape(lead["description"])}</li>' for lead in products[key])
        html.append('</ul></details>')
    html.append(evidence_panel(rows,allocations,events,topics))
    html.append('<h2>Estimated time by purpose</h2><section>')
    for label, minutes in totals.most_common():
        html.append(f'<aside>{escape(label)}<br><strong>{minutes:.1f} min · {minutes/available:.1%}</strong></aside>')
    html.append('</section><h2>Chat evidence</h2>'
                '<p>Visits locate a conversation. No visit establishes when a topic came up or how long it took. '
                'Planning social contact or researching exercise earns no minutes towards those goals.</p>')
    grouped = defaultdict(list)
    for t in topics:
        grouped[t['provider'],t['source_id']].append(t)
    for (provider,cid), group in grouped.items():
        t = group[0]
        label = (f'{t["visits"]} visits · first {t["first_visit"]} · last {t["last_visit"]}'
                 if t['visits'] else 'No matched visits')
        title = f'{provider} · {cid or "unlinked topics"} · {label}'
        html.append(f'<aside><details><summary>{escape(title)}</summary><ul>')
        html.extend(f'<li>{escape(item["topic"])}</li>' for item in group)
        html.append('</ul></details></aside>')
    html.append('<h2>Timeline</h2>')
    for (a,z,label,p),slot in zip(rows, products["timeline"]["clock"], strict=True):
        line = f'<time>{a:%H:%M:%S} – {z:%H:%M:%S}</time>'
        if slot["status"] == "unknown":
            title = "Unresolved" if label=="Unresolved" else "Unresolved · " + label
            findings = "".join(
                f'<br><strong>{item["at"][11:19]}</strong> {escape(item["activity"])}'
                for item in highlights if item["kind"] == "finding" and a <= datetime.fromisoformat(item["at"]) < z
            )
            html.append(f'<article class="gap">{line}<div><b>{escape(title)}</b><br>'
                        f'{escape(slot["observed"])}{findings}</div></article>')
            continue
        if not p:
            html.append(f'<article class="gap">{line}<span>{escape(label)}</span></article>')
            continue
        key = str(p["evidence"])
        result = escape(p['outcome'] or 'No outcome recorded')
        note = '' if key in seen or not p['outcome'] else f'<br>Possible outcome · {result}'
        seen.add(key)
        prefix = "Estimate · " if slot.get("estimate") == "context" else ""
        html.append(f'<article>{line}<div><strong>{prefix}{escape(p["activity"])}</strong>'
                    f'<br>{escape(p["purpose"] or p["decision"])} · {escape(label)}{note}'
                    f'<br><small>{escape(" + ".join(p["sources"]))} / {escape(p["decision"])} · {(z-a).total_seconds()/60:.1f} estimated min</small></div></article>')
    html.append('</html>')
    target.write_text(''.join(html), encoding='utf8')
    return totals
