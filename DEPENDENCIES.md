# PQM dependency audit

PQM can share code for moving records and reading files. Keep decisions about whose work counts, which occurrence is complete and what gets booked in PQM. Measure source maintenance and the signed Mac bundle separately. A smaller Python adapter can still pull in a large executable.

## Where reuse pays

| Priority | Area | Decision and cost | Acceptance check |
|---|---|---|---|
| 1 | Collector uploads | Use the existing HTTPX client and one Neon request function for activity, scans, Claude receipts and mail. Use [itertools.batched](https://docs.python.org/3.12/library/itertools.html#itertools.batched) on Python 3.12+. Low effort. | Exact SQL parameter order, destination restrictions, last partial batch, failed scan count and replay. |
| 2 | Strava | Evaluate [stravalib](https://github.com/stravalib/stravalib) against the two live collection paths. Medium effort plus athlete authorization. The web client, browser extension and native host are the largest plausible group of removable adapters. | Compare activity IDs, sport, UTC start, elapsed seconds, account binding, pagination and unattended token renewal. Keep ZIP recovery. Retire a path only after replay and scheduled imports agree. |
| 3 | Messenger | Check new [fbchat-v2](https://pypi.org/project/fbchat-v2/) releases before rebuilding the pinned helper. Medium effort on the Mac. Version 2.4.2 still needs the bridge workaround documented in CONTRACT.md. | Verify registration, encrypted and ordinary messages, owner binding and offline replay before deleting the Go shim and build script. Playwright also serves Messenger, so switching Strava alone cannot remove it. |
| 4 | Home Assistant | Consider the [MCP Python SDK](https://github.com/modelcontextprotocol/python-sdk) if the transport changes. The small synchronous client only owns initialization and calls. Most of recorder.py checks enrolled sensors, history pages and household events. Medium integration cost. | Preserve host validation, chronological paging, changed-total rejection, and per-sensor failure reporting. Measure frozen app size. |
| 5 | AI journal | Trial [Worklog](https://github.com/cathrynlavery/worklog) only if explicit agent checkpoints add evidence beyond final responses. It needs agent participation and a journal importer. | Measure missed outcomes and duplicate task matches on the same sessions. Verify Windows support first. The [PyPI distribution named agent-worklog](https://pypi.org/project/agent-worklog/) belongs to another project. |

## Strava migration check

The [athlete activities endpoint](https://developers.strava.com/docs/reference/#api-Activities-getLoggedInAthleteActivities) supplies the four inputs for workout records. Map id to the existing string ID, start_date to UTC, elapsed_time to seconds and sport_type to the sport. Use elapsed time including pauses. Discard routes, names and descriptions before storage. Compare against the current output for an overlapping week including a paused activity.

The [authorization flow](https://developers.strava.com/docs/authentication/) requires a registered app and athlete consent. Request activity:read for ordinary activities. Only You entries require activity:read_all. Check for the enrolled athlete and store rotated refresh tokens privately. Test a refresh and a second sync with no duplicate exercises. The 237 lines in strava_feed.py, strava_native.py and strava_chrome/worker.js are the existing surface area, not expected savings. Subtract the replacement adapter, authorization and packaging work before deciding.

## Transcript replacement test

Compared [Claudexer 0.4.0](https://pypi.org/project/claudexer/0.4.0/) with ai_time.py on 104 local JSONL files. No transcript content is required in the report.

| Provider | Files | PQM prompts | Claudexer prompts | Same text | Same text and instant |
|---|---:|---:|---:|---:|---:|
| Codex | 81 | 1,863 | 2,913 | 1,862 | 0 |
| Claude Code | 23 | 273 | 287 | 261 | 261 |

Sample by file modification time, 12–25 December 2026 inclusive in Auckland. Read whole files under the December Codex sessions directory and Claude projects, excluding subagents directories. For each file compare PQM's provider reader with Claudexer's user_prompts(read_session(path, provider)). Intersect multisets per file, first on exact text and then on text plus parsed timestamp. Repeated turns count separately. These are compatibility measurements, not a count of genuine human messages.

PQM links imported messages using the recorded instant and checks the text length. Codex client IDs distinguish typed turns from imported history. A replacement must preserve those links, skip agent traffic, handle compressed logs and tolerate a partial last line. Claudexer also raises the Python floor for the standalone chat hook and includes a terminal UI. Keep the existing readers. For outcomes, test the [Codex](https://developers.openai.com/codex/hooks/) and [Claude Code](https://code.claude.com/docs/en/hooks) Stop events with redaction and replay before introducing another journal.

## Other boundaries

- **Calendar and scheduling.** Calendar data arrives as JSON. The Google API client would duplicate the connector. Use csv and zoneinfo for input. [OR-Tools](https://developers.google.com/optimization/scheduling) could solve placement constraints, but would require explicit models of recurring occurrences, leave, family commitments, ranking and review gates. Keep the planner unless a fixture comparison demonstrates better schedules.
- **Messaging and device activity.** Keep signal-export, typedstream and the existing platform bindings. Local database readers restrict which accounts and fields enter Neon. A generic export must preserve that selection, contact ambiguity checks and source IDs before replacing them.
- **Reconstruction and reports.** SQL deduplication, evidence links, non-overlapping minutes, task attribution and the offline reports encode PQM's rules. A dataframe or reporting framework adds packaging cost without removing those rules.
- **Distribution.** Windows runs the checkout. The Mac uses a signed PyInstaller app with native helpers. Compare clean builds on the same Mac and run the permission and restart checks in activity.md before claiming a reduction in installed size.
