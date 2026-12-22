# What pqm needs from the collector

## The goal
Corrin works in tunnel vision. pqm is a personal assistant that works out how he spent each day, compares it with how he wants to spend his time, and nudges him towards what he's missing: exercise, friends, neglected projects.

It can only do that if it can reconstruct yesterday without asking him. The collector's job is to make that possible.

## Timeline and events reconstruction

Collectors write independent events into the private Neon database with exact times, scoped source IDs, names, direction and original wording. Capture user prompts, message text, browser titles and Gmail snippets. Preserve a distinct observation for every turn and visit. Do not classify or combine them at collection. A measured state transition such as a hob starting or stopping can replace repetitive power samples.

The cloud reviewers read their own user turns. Only a native sent_at with an offset and a conversation ID places an item on the clock. Untimed subjects stay available with their provider and revision. The reconstruction step reads day_input in Neon. It owns cross-source inference, highlights and elapsed time. The planner consumes reconstruction.timeline, possible_done and possible_new from the saved sheet. Inspect events only to investigate an ambiguity or failure. A brushing session is a note only. Pauses of up to two minutes off the charger stay within one note. Active seconds exclude pauses. A missing stop or an implausible run over ten minutes leaves duration unknown.

## Questions pqm has to answer about any day
- Where was he, and from when to when? Close enough to tell his office from the shop next door.
- What was he working on or looking at, and for how long?
- Who was he in touch with?
- What exercise did he do: when, how long, and what was it?
- When did he get up, have dinner and go to bed?
- For any blank: did nothing happen, or did a collector stop?

If a source doesn't help answer one of these, leave it out. If you know a better source, use it.

## What's missing now
Where he was, the kitchen, messages and calls are good. Still needed, most urgent first:
1. **What each AI chat was about.** pqm has to put his time against the right project, and the folder can't tell it: the biggest chat of 22 December sits in `C:\Users\User\source`, and a chat in a project's folder can be about something else. For every chat from 15 December, someone reading the database should be able to say which project it was for. If a chat moves on to something else, that should show too.
2. **Chats in the browser and on his phone** (claude.ai, ChatGPT). Chrome records exact conversation UUIDs on recognised URLs. A visit does not establish that a prompt was sent.
3. **The current kitchen Mac mini.** Nothing comes from it yet.
4. **Exercise.** Waiting on Corrin to log in to Strava.

## Constraints
- **Raw facts only.** Don't interpret, merge, round or tidy. pqm does that, and can redo it when it gets something wrong.
- **Stable ids.** Everything needs an id that survives a rename, because pqm joins on ids and never on text.
- **Readable.** It's one person's private database. Keep the human name beside every id, so either of us can debug it by looking.
- **Exact times**, with their time zone.
- **Late data and gaps heal themselves.** Laptops sleep.
- **Fresh by 05:45 NZ**, for the 06:00 run.
- **Only Corrin's.** Other people's phones, cars and computers are in the same Home Assistant. Leave them out.
- **No secrets.** Withhold suspected credentials and session secrets before upload. Mark coverage with withheld. Treat Neon as highly sensitive. Never log source wording, put it in Git or include it in the planner's reports.

## How is up to you
Tables, feeds, schedules and code are your call. `ids.sql` has tables pqm made for positions, readings and exercise. Use them, change them or replace them, and say here what you did. pqm will fit itself to it.

## Done when
Someone can pick any day from 15 December and answer the questions above from the database alone. Write what you built, and anything you couldn't get, below this line.

---

## Collector handoff

### Daily time accounting

Review the Neon evidence using `review_day` as described in morning.md. Run `day.py` with `day_input(day)` and publish its saved.json with `save_day`. Every screen allocation uses `reconciliation(day)`. Compare `review_output(day)` against the previous saved version before planning. The planner reads `day_time_now` and `time_counted`. Raw observations and the estimated timeline serve different questions. Never add their durations together.

Install `chat_reviews.sql`, `review_context.sql`, `purpose.sql`, `reconcile.sql`, `events.sql`, `source_words.sql`, `review_day.sql`, `live.sql` and `review_output.sql` after their source schemas exist. Populate `review_catalog` with verified goal IDs and explicit purpose IDs. `review_options(day)` snapshots that catalog once per day. Refresh catalog labels and IDs when the goals change. Register each browser machine, profile and app ID in `review_browsers`. Reconstruction assigns refs by provider, review revision and position after comparing sources. Unknown purposes stay null. For cloud chats, only consecutive timed user turns with the same conversation and purpose support a prompt estimate of up to 15 minutes.

Local coding interpretations use `session_purpose` and an exact session and first prompt key in `session_proposals`. Reconstruction must use only evidence stored in Neon. Never treat a workspace as a goal. Estimate between prompts in the same annotated activity up to 15 minutes apart. When another session interrupts, count only up to the first switch, and only if that switch occurs within two minutes and the original activity resumes within the 15-minute window. Browser estimates require two consecutive visits within two minutes to the same conversation with one consistent purpose and matching foreground use. Shared estimates count once. One foreground purpose wins against a competing prompt estimate. Ambiguous evidence remains unresolved.

Allocated rows with a confirmed activity and Todoist link have status assigned. A classified row has an identified purpose with no verified goal link. Unknown and classified minutes cannot earn goal credit. Keep purpose observations unlinked until confirmed. Check the versioned sheet coverage for unclassified sessions and untimed topics. Missing or stale reconciliation is a build error. The planner must never reconstruct minutes independently.

Apply `purpose.sql` after the chat and activities schemas, before `live.sql`. Planner interpretations belong in `session_purpose`. Anchor each to the actual session ID and first and last prompt timestamps on one NZ day. Keep the intended purpose, observed activity, proposed allocation and possible outcome separate. Store short descriptions only. Use an activity ID only after establishing the budget it belongs to. A change of subject needs another row. The coding hooks supply original prompts, timestamps and IDs. An unreviewed session has no automatic classification.

`purpose_timeline(day)` estimates between adjacent prompts in the same annotated stretch up to 15 minutes apart. Day building clips estimates to computer blocks. `purpose-DAY.html` includes the proposed allocations, gaps and review topics. Only explicit activity links can allocate that time in the planner. A browser visit, message, place or project label alone does not demonstrate time spent exercising or socialising.

The provider and NZ day identify a batch of user turns. Retain native conversation and message IDs, original wording and native timestamps when available. Record coverage limits. A missing timestamp stays unknown. The morning job reads public.reconstruction_input(day) in Neon. Apply source_words.sql after the activity, collector, chat, review and event schemas. See chat_review.md.

The signed collector opens the shared review prompt in the dedicated Claude Chrome profile at 05:12 NZ. Claude searches its own history and submits user turns to Neon. One native turn stays one record. Titles and excerpts must be distinguished from full turns. The collector checks the focused draft, conversation navigation and receipt count. Browser content can be cached by Chrome. No conversation history is exported to the collector. The Mac needs a signed-in GUI session, Accessibility permission, a current Claude login and the Neon connector in Claude.

Apply `claude_receipt.sql` after `chat_reviews.sql` and deploy `chat_review.md` beside the Mac config. The collector checks for a receipt from the same provider and day after the send marker. That cannot distinguish two simultaneous successful Claude submissions. A partial review can have zero topics. The marker prevents another Return on restart. An interrupted send needs checking against Claude and Neon before retrying. The job can start through 05:44 NZ. A sign-in error needs interactive renewal. No password is stored by PQM.

The always-on host is the repurposed MacBook. Its operating system still calls it Kitchen-Macbook-M2. The recipes Mac is a different computer. The signed PQM Collector app continues to upload Messages, Signal and calls. One LaunchAgent runs the signed app. Windows uploads its own screen activity only.

### Finding a day

Use Pacific/Auckland midnight boundaries on the original timestamptz columns. For example, to inspect the first day and the observations either side of a gap, change the bounds here.

```sql
set time zone 'Pacific/Auckland';
select * from home.history
where at >= date '2026-12-15' and at < date '2026-12-16'
order by at, sensor_id;
select * from collector.screen
where at < date '2026-12-16' and coalesce(end_at,at) >= date '2026-12-15'
order by at, machine, source;
select * from collector.status order by computer, label;
select * from home.health order by id;
```

- **Location and household**. All five registered sensors were replayed from 15 December 2026 NZ midnight. Both trackers have coordinates on each date through 22 December. `home.history` joins the raw observations to names and stable IDs. `at` is HA last_updated, including coordinate-only changes. `changed_at` is last_changed. Missing coordinates stay null, including Tesla unknowns. `home.positions` and `home.readings` still work with ids.sql. Use history for double precision accuracy, original state strings, and raw power events. The power events are **not five-minute means**. The five-minute assumption in clues.py needs review. GPS accuracy and sample spacing can prevent distinguishing adjacent shops. There are no inferred stops, meals, sleep or workouts.
- **Screens**. Join by machine UUID, source, event_id and at. Chrome uses local visit IDs and profile-scoped URL IDs with a domain label, original page title and Chrome search terms for that URL ID. Browser paths, credentials, URL parameters and synced visits of unverified origin are excluded. Domain labels omit subdomains and can be ambiguous. Raw open_us and foreground_us are Chromium microseconds including sentinels. Zero open time can be unfinished. Null is missing. Replays refresh duration fields. Native app samples every 15 seconds use bundle IDs on macOS and volume/file IDs on Windows. A file replacement can change a Windows ID. Samples have no inferred end time and say nothing about attention. The one-time Mac Knowledge import includes actual start and end times. macOS denied the scheduled Knowledge read, so look for foreground samples going forward.
- **Coverage gaps**. Chrome observations on the repurposed Mac start on 22 December. The Windows history covers only part of the period. Foreground sampling starts on 22 December. No verified local feed from the work computer or the current kitchen Mac mini. The router's separate generic Mac lease was not enrolled. No retroactive desktop reconstruction for missing intervals.
- **Exercise**. `public.exercise` retains source, activity ID, start, end from elapsed seconds, and sport. The Mac runs [strava-sync](https://github.com/simonsterneder/strava-sync/tree/1f2796bed1e4d24769013c77ce489319eaf4c6b8) through strava_feed.py at 05:05 and 17:05 NZ. It checks the enrolled athlete and replays pages back to the cutoff. The upstream project warns of terms and reliability risks with unofficial website access. The local SQLite store gets only the fields used for exercise. No descriptions, routes, login material or message bodies go to pqm. An English Strava archive named strava.zip in the private collector directory can also be imported.
- **Health**. `collector.scans` records each window, count and error class. `collector.status` shows the most recent attempt and last success. For foreground sampling also check latest_event. The watch job records signed app checkpoints and subsequent failures. A failed attempt retains the last successful scan. A new received_at alone does not prove that app ran. `home.scans` records completed windows including zero updates. Missing or stale windows mean unknown coverage. An empty successful scan only proves the source returned no events. The Windows HA rows are initial backfill runs. Use the Mac for subsequent HA health.

### Operating the collectors

At verification on 22 December, Neon held 1,199 coordinate pairs, 170 tracker updates without coordinates and 8,526 household events. The dedicated Strava profile requires sign-in and athlete enrolment. No workouts were verified. Check collector.status for a successful Strava scan before treating an empty exercise table as evidence.

### Strava in the default Chrome profile

The interactive browser reached the dashboard, but the separate background process received a redirect to login. Chrome restricts remote debugging of its default data directory. The default-profile test uses a Manifest V3 extension and a Mac native messaging host. It needs no remote debugging. Chrome makes requests to www.strava.com while signed in and sends only the athlete ID for the account check and the four workout fields for import. No cookies or account credentials pass through native messaging. The same exercise keys deduplicate both import paths.

The Mac installer registers PQM Collector as the native host. Load the strava_chrome directory (deployed at ~/PQM-Strava) in the default profile via chrome://extensions. Verify the signed-in athlete first. Click PQM Strava to enrol that account and sync. A different athlete fails the check. The extension scans at Chrome startup and 05:05 Mac local time while Chrome is running. Check source `strava-chrome` in collector.status. A missing row means no scan has reached Neon. The same unofficial-access warning applies as for strava-sync.

Apply collector.sql after ids.sql and the chat_writer setup. The Mac runs local.pqm.collector at login and hourly at :25 including 05:25 NZ. The verified replay takes under two minutes. Each scan reads up to ten days of retained HA detail, never earlier than the cutoff, and all eligible local Chrome history. A longer outage can outlast retention. Windows runs at sign-in, hourly and 05:20 with missed starts enabled. A sleeping or disconnected machine can miss 05:45. Local foreground samples queue until acknowledged. A successful scan cannot prove HA itself stayed online.

Mac files live in ~/.pqm-activity, Windows state in ~/.chatlog-data. Keep config.json, collector-id, collector.json, ha-endpoint and the isolated browser profile private and off Git. Preserve collector-id across machine renames. Each profiles entry maps a Chrome profile directory to the approved Google account ID. The Mac home list binds HA platform and unique_id to a pinned registry entry id. A replacement device requires new enrolment. The Mac uses the existing LAN HA MCP service at a private address because its DNS does not resolve the router hostname. This endpoint uses HTTP on the home LAN.

Use activity.md for build and permission instructions. Keep all private state in ~/.pqm-activity. Windows uses schedule-collector.ps1 with .venv/activity.

### Mac collection

One signed PQM Collector app runs under local.pqm.collector. Its workers share its identity. Check service.log for exits, runs.log for Apple, Signal and calls, and collector.health for individual checkpoints.

* The supervisor checks every ten minutes at :05, :15 and so on. It retries failed sources and requests a morning refresh between 05:10 and 05:45. Apple covers iMessage, SMS and RCS. A closed lid can cause Keychain error -25320 in dark wake. Verify the AC display and unlock the Mac via RustDesk if prompted.
* **imports** runs at :05 and :35. WhatsApp Desktop needs a linked phone and a locally synced ChatStorage.sqlite. The read-only query imports direct and group message metadata for recognised message types. It skips unknown types and broadcasts. It rechecks four days and replays from 15 December at 05:05 and 05:35. A local scan does not establish that the phone has synced.
* **Discord** reads only the owner's sent messages from a personal Discord data package at ~/.pqm-activity/discord.zip. Include Account and Messages. Replacing the file triggers a replay. The ZIP timestamp bounds the import, and Discord may have prepared the export earlier. There is no live incoming DM feed. Never treat export coverage as a continuous connection.
* **facebook** uses fbchat-v2 2.4.2 with Playwright 1.66.1 in facebook-env and the pinned helper at facebook-env/bridge-updated. With Go 1.26.12 on PATH, run `venv/bin/python build_messenger.py` beside messenger_store.go. The builder tests the upstream bridge package and installs the binary atomically. The binary distributed with fbchat-v2 2.4.2 bundles an August dependency that gets HTTP 404 during device registration. The builder pins mautrix/meta v0.2612.0. The Go adapter explicitly rejects unsupported WhatsApp-only WASA store calls. WhatsApp is collected independently from its desktop database. Start `open -n "/Applications/PQM Collector.app" --args --facebook-login` in the Mac desktop session. Only the dedicated Chrome profile is used. The first successful sign-in binds the owner. The listener requires both ordinary and encrypted connectivity. Its scan is a heartbeat. It cannot certify historical coverage. The private retry queue holds unsent events and original message text until upload. Event IDs deduplicate retries in Neon. Sender names are unavailable on some events.

### Closed lid

Build remote_screen.m as ~/.pqm-activity/pqm-display with the macOS frameworks it imports. The app manages a 1600 by 900 software display on AC power. It uses private CoreGraphics classes and requires a logged-in session. FileVault can require a local unlock after reboot. Changing displays during RustDesk use can interrupt capture.

### WeChat

The collector checks WeChat Accessibility structure without reading message text or window titles. A reusable control ID cannot identify a message. Check wechat.json for counts and collector.health for the reason collection is blocked.

### Daily timeline

Use public.reconstruction_input(day) for the combined private event stream. Query activity.timeline_events for the report-safe projection. The detail column contains the typed event, source identifiers and available display names. day_input supplies these in events and day.py writes a private timeline-DAY.html even if the planner lacks location or task mappings. Keep this file out of Git. The Mac collects its own activity. Coding hooks and browser history on the originating machine identify their own sessions. A visit is evidence that a browser opened a site. Only coding hooks and logs identify prompt times and lengths. SDK and subagent events are excluded from the default display.

For every enrolled Home Assistant source set metric and threshold in collector.json from home.sensors.metric_id and working_above, joined by the exact registry_id. Update both when changing a threshold. Only send changed light states and position tuples. The collector sends the observed start and stop of each completed cooking run of at least three minutes, joining thermostat gaps up to fifteen minutes. The last stop needs fifteen minutes of quiet. The app cannot establish who cooked or when eating ended. Foreground spans stop at an app ID change, a gap of 45 seconds or a UTC hour boundary. Durations cover only observed samples.

Open the dedicated Strava login using `open -n '/Applications/PQM Collector.app' --args --strava-login`. Sign in and quit that browser instance. Confirm the background replay against the same athlete ID.
