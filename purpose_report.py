"""Render the NZ day's interpreted activity in a private, offline file."""
from collections import Counter, defaultdict
from datetime import datetime
from html import escape

from assign import portions


def render_purposes(day, blocks, spans, topics, target):
    totals = Counter()
    rows = []
    seen = set()
    for b in blocks:
        begin, finish = (datetime.fromisoformat(b[k]) for k in ('start','end'))
        if b['kind'] != 'computer':
            label = b['kind']
            if b.get('place'):
                label += ' / ' + b['place']['name']
            rows.append((begin, finish, label, None))
            continue
        for a, z, p in portions(b, spans):
            rows.append((a, z, p['allocation'] if p else 'Unresolved', p))
            if p:
                totals[p['allocation']] += (z-a).total_seconds()/60

    available = sum((datetime.fromisoformat(b['end'])-datetime.fromisoformat(b['start'])).total_seconds()/60
                    for b in blocks if b['kind'] not in ('getting up','dinner'))
    estimated = sum(totals.values())
    html = ["""<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none';style-src 'unsafe-inline'">
<title>PQM · Purpose review</title><style>
body{max-width:960px;margin:3rem auto;padding:0 1rem;background:#f7f7f0;color:#193d3c;font:16px/1.5 system-ui}
h1{font:38px Georgia}h2{font-size:18px}article,aside{padding:12px;background:white;border-bottom:1px solid #dde2db}
article{display:grid;grid-template-columns:175px auto;gap:10px}small,time{color:#46685f}
summary{cursor:pointer}strong{color:#116553}.gap{background:transparent;color:#61736c}
section{display:flex;gap:10px;flex-wrap:wrap}aside{border-top:3px solid #468475}
@media(max-width:580px){article{display:block}}</style>""",
        f'<small>PQM &nbsp; / &nbsp; PACIFIC AUCKLAND</small><h1>{escape(day)} · What the day was for</h1>',
        '<p>Estimates use gaps of up to 15 minutes between consecutive prompts in the same activity. '
        'They can include time waiting for a response or miss time spent working offline. '
        'An outcome is a lead for review. No task is closed or goal credited by this report.</p>',
        f'<p><strong>{estimated:.1f} of {available:.0f} minutes</strong> estimated from coding sessions. '
        'The denominator excludes getting up and dinner. Other activities and gaps appear below.</p>',
        '<h2>Proposed allocations from coding sessions</h2><section>']
    for label, minutes in totals.most_common():
        html.append(f'<aside>{escape(label)}<br><strong>{minutes:.1f} min · {minutes/available:.1%}</strong></aside>')
    html.append('</section><h2>Chat topics without measured time</h2>'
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
    for a,z,label,p in rows:
        line = f'<time>{a:%H:%M:%S} – {z:%H:%M:%S}</time>'
        if not p:
            html.append(f'<article class="gap">{line}<span>{escape(label)}</span></article>')
            continue
        key = p['session_id'],p['first_at']
        result = escape(p['outcome'] or 'No outcome recorded')
        note = '' if key in seen else f'<br>Possible outcome · {result}'
        seen.add(key)
        html.append(f'<article>{line}<div><strong>{escape(p["activity"])}</strong>'
                    f'<br>{escape(p["purpose"])} · {escape(label)}{note}'
                    f'<br><small>Session {int(p["session_id"])} · {(z-a).total_seconds()/60:.1f} estimated min</small></div></article>')
    html.append('</html>')
    target.write_text(''.join(html), encoding='utf8')
    return totals
