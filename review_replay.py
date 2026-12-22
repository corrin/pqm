"""Render a private comparison of independent estimates and one NZ clock."""
from collections import Counter
from html import escape
from pathlib import Path
import argparse
import json


def duration(seconds):
    hours, rem = divmod(round(seconds), 3600)
    minutes, seconds = divmod(rem, 60)
    return f"{hours}h {minutes:02}m {seconds:02}s" if hours else f"{minutes}m {seconds:02}s"


def render(day, rows, destination):
    totals = Counter()
    labels = {}
    decisions = Counter()
    lines = []
    last = None
    for row in rows:
        if row["b"] <= row["a"] or (last and last > row["a"]):
            raise ValueError("Overlapping or invalid intervals")
        last = row["b"]
        seconds = float(row["seconds"])
        ref = row["ref"]
        labels[ref] = row["label"].removeprefix("* ") if ref else "Unresolved"
        totals[ref] += seconds
        decision = row["decision"]
        decisions[decision] += seconds
        desc = row["activity"] or labels[ref]
        if decision == "foreground":
            desc = f"Foreground estimate supersedes {desc}"
        if decision == "unresolved":
            desc = "Conflicting evidence"
        source = " + ".join(row["sources"])
        lines.append(f'<tr class="{escape(decision)}"><td>{escape(row["a"][:8])} – {escape(row["b"][:8])}</td>'
                     f'<td><b>{escape(labels[ref])}</b><br>{escape(desc)}</td>'
                     f'<td>{escape(source)}<br>{escape(decision)}</td><td>{duration(seconds)}</td></tr>')
    total = sum(totals.values())
    cards = "".join(f"<li>{escape(labels[k])}<br><b>{duration(v)}</b></li>" for k,v in totals.most_common())
    html = f"""<!doctype html><html lang="en-NZ"><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>PQM · One clock</title>
<style>
body{{max-width:1000px;margin:2rem auto;padding:0 1rem;background:#f6f6ef;color:#1b3735;font:16px/1.5 system-ui}}
h1{{font:36px Georgia}}ul{{display:flex;gap:10px;flex-wrap:wrap;padding:0}}li{{list-style:none;background:white;padding:12px;flex:1 0 200px;border-top:4px solid #236756}}
table{{width:100%;border-collapse:collapse;background:white;text-align:left;font-size:14px}}
td,th{{padding:10px;border-bottom:1px solid #dae4e1}}th{{background:#184842;color:white}}td:first-child{{font-variant-numeric:tabular-nums}}
.shared{{background:#d2efdf}}.foreground{{background:#fbe8c9}}.unresolved{{background:#ffd6ce}}
details{{padding:12px;background:white;margin-bottom:1em}}summary{{cursor:pointer}}div{{overflow:auto}}
</style>
<small>PQM / {escape(day)} / Pacific Auckland</small><h1>{duration(total)} across the timed evidence</h1>
<p>Green shows {duration(decisions['shared'])} of agreement counted once.
Amber shows {duration(decisions['foreground'])} where a foreground estimate takes priority.
Unresolved conflicts account for {duration(decisions['unresolved'])}.</p>
<ul>{cards}</ul>
<details><summary>How to read this trial</summary>
<p>Times are estimates. Consecutive prompts in one activity can span up to 15 minutes.
Browser estimates require two adjacent visits to the same conversation within two minutes,
one proposed purpose across its topics, and Chrome in the foreground on that machine.
An open page can still be idle. Gaps and untimed topics have no duration here.
The labels are proposals. This report makes no changes to goal totals or tasks.</p></details>
<div><table><thead><tr><th>NZ time</th><th>Proposed purpose and evidence</th><th>Sources</th><th>Duration</th></tr></thead>
<tbody>{''.join(lines)}</tbody></table></div></html>"""
    destination.write_text(html, encoding="utf-8")
    return totals


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("day")
    parser.add_argument("input", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    render(args.day, json.loads(args.input.read_text(encoding="utf8")), args.output)
