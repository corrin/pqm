# What pqm needs from the collector

## The goal
Corrin works in tunnel vision. pqm is a personal assistant that works out how he spent each day, compares it with how he wants to spend his time, and nudges him towards what he's missing: exercise, friends, neglected projects.

It can only do that if it can reconstruct yesterday without asking him. The collector's job is to make that possible.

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
2. **Chats in the browser and on his phone** (claude.ai, ChatGPT). Today only the site's name is recorded, so neither the chat nor its subject is known.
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
- **No secrets.** Nothing that could log someone in, and no message text. A chat's title or a short subject is fine; what was said in it isn't.

## How is up to you
Tables, feeds, schedules and code are your call. `ids.sql` has tables pqm made for positions, readings and exercise. Use them, change them or replace them, and say here what you did. pqm will fit itself to it.

## Done when
Someone can pick any day from 15 December and answer the questions above from the database alone. Write what you built, and anything you couldn't get, below this line.

---

## Collector handoff

The always-on host is the repurposed MacBook. Its operating system still calls it Kitchen-Macbook-M2. The recipes Mac is a different computer. The signed PQM Collector app continues to upload Messages, Signal and calls. Companion LaunchAgents use the same private Neon writer. Windows uploads its own screen activity only.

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
- **Screens**. Join by machine UUID, source, event_id and at. Chrome uses local visit IDs and profile-scoped URL IDs with a domain label. Browser paths, credentials, queries, titles and synced visits of unverified origin are excluded. Domain labels omit subdomains and can be ambiguous. Raw open_us and foreground_us are Chromium microseconds including sentinels. Zero open time can be unfinished. Null is missing. Replays refresh duration fields. Native app samples every 15 seconds use bundle IDs on macOS and volume/file IDs on Windows. A file replacement can change a Windows ID. Samples have no inferred end time and say nothing about attention. The one-time Mac Knowledge import includes actual start and end times. macOS denied the scheduled Knowledge read, so look for foreground samples going forward.
- **Coverage gaps**. Chrome observations on the repurposed Mac start on 22 December. The Windows history covers only part of the period. Foreground sampling starts on 22 December. No verified local feed from the work computer or the current kitchen Mac mini. The router's separate generic Mac lease was not enrolled. No retroactive desktop reconstruction for missing intervals.
- **Exercise**. `public.exercise` retains source, activity ID, start, end from elapsed seconds, and sport. The Mac runs [strava-sync](https://github.com/simonsterneder/strava-sync/tree/1f2796bed1e4d24769013c77ce489319eaf4c6b8) through strava_feed.py at 05:05 and 17:05 NZ. It checks the enrolled athlete and replays pages back to the cutoff. The upstream project warns of terms and reliability risks with unofficial website access. The local SQLite store gets only the fields used for exercise. No descriptions, routes, login material or message bodies go to pqm. An English Strava archive named strava.zip in the private collector directory can also be imported.
- **Health**. `collector.scans` records each window, count and error class. `collector.status` shows the most recent attempt and last success. For foreground sampling also check latest_event. The watch job records signed app checkpoints and subsequent failures. A failed attempt retains the last successful scan. A new received_at alone does not prove that app ran. `home.scans` records completed windows including zero updates. Missing or stale windows mean unknown coverage. An empty successful scan only proves the source returned no events. The Windows HA rows are initial backfill runs. Use the Mac for subsequent HA health.

### Operating the collectors

At verification on 22 December, Neon held 1,199 coordinate pairs, 170 tracker updates without coordinates and 8,526 household events. The dedicated Strava profile requires sign-in and athlete enrolment. No workouts were verified. Check collector.status for a successful Strava scan before treating an empty exercise table as evidence.

### Strava in the default Chrome profile

The interactive browser reached the dashboard, but the separate background process received a redirect to login. Chrome restricts remote debugging of its default data directory. The default-profile test uses a Manifest V3 extension and a Mac native messaging host. It needs no remote debugging. Chrome makes requests to www.strava.com while signed in and sends only the athlete ID for the account check and the four workout fields for import. No cookies or account credentials pass through native messaging. The same exercise keys deduplicate both import paths.

On the repurposed Mac, strava_native.py lives alongside collector.py and strava_feed.py. Run `venv/bin/python strava_native.py --install` from ~/.pqm-activity to register the native host. Load the strava_chrome directory (deployed at ~/PQM-Strava) in the default profile via chrome://extensions. Verify the signed-in athlete first. Click PQM Strava to enrol that account and sync. A different athlete fails the check. The extension scans at Chrome startup and 05:05 Mac local time while Chrome is running. Check source `strava-chrome` in collector.status. A missing row means no scan has reached Neon. The same unofficial-access warning applies as for strava-sync.

Apply collector.sql after ids.sql and the chat_writer setup. The Mac runs local.pqm.collector at login and hourly at :25 including 05:25 NZ. The verified replay takes under two minutes. Each scan reads up to ten days of retained HA detail, never earlier than the cutoff, and all eligible local Chrome history. A longer outage can outlast retention. Windows runs at sign-in, hourly and 05:20 with missed starts enabled. A sleeping or disconnected machine can miss 05:45. Local foreground samples queue until acknowledged. A successful scan cannot prove HA itself stayed online.

Mac files live in ~/.pqm-activity, Windows state in ~/.chatlog-data. Keep config.json, collector-id, collector.json, ha-endpoint and the isolated browser profile private and off Git. Preserve collector-id across machine renames. Each profiles entry maps a Chrome profile directory to the approved Google account ID. The Mac home list binds HA platform and unique_id to a pinned registry entry id. A replacement device requires new enrolment. The Mac uses the existing LAN HA MCP service at a private address because its DNS does not resolve the router hostname. This endpoint uses HTTP on the home LAN.

Use the existing Python environment with httpx and, on macOS, PyObjC. Run install_mac_collector.py from that environment after installing the pinned strava-sync checkout in the Mac state directory with its own .venv, playwright and httpx. The installer matches the unattended browser's keychain settings to interactive Chrome. Run strava-sync/.venv/bin/python strava_feed.py --login from that directory for interactive authorization. Scheduled jobs never prompt for login. Windows uses schedule-collector.ps1 from the checkout with .venv/activity. Check collector.log, foreground.log and strava.log locally on the Mac. The original messaging app writes runs.log.

### Mac messaging jobs

Run the jobs from the private ~/.pqm-activity directory. Keep config.json, databases, browser profiles, logs, exports and device files outside Git. Deploy activity.py, chrome_history.py, collector.py, mac_jobs.py, activity_watch.py, local_imports.py, facebook_feed.py and facebook_session.py alongside the existing signed app support files. Register with `venv/bin/python mac_jobs.py watch imports facebook`. Run this from the logged-in Mac account. Each job has its own plist in ~/Library/LaunchAgents.

* **watch** checks the signed app every ten minutes at :05, :15 and so on. It retries a failed source through the signed app and requests a morning refresh in the 05:10?05:45 window. The apple scan covers iMessage, SMS and RCS together. Signal needs an accessible login Keychain. A closed lid can cause Keychain-25320 in dark wake. Verify the AC-powered display agent and unlock the Mac via RustDesk if prompted. If access is still denied, see activity.md for interactive authorisation. The watcher never changes Keychain settings.
* **imports** runs at :05 and :35. WhatsApp Desktop needs a linked phone and a locally synced ChatStorage.sqlite. The read-only query imports direct and group message metadata for recognised message types. It skips unknown types and broadcasts. It rechecks four days and replays from 15 December at 05:05 and 05:35. A local scan does not establish that the phone has synced.
* **Discord** reads only the owner's sent messages from a personal Discord data package at ~/.pqm-activity/discord.zip. Include Account and Messages. Replacing the file triggers a replay. The ZIP timestamp bounds the import, and Discord may have prepared the export earlier. There is no live incoming DM feed. Never treat export coverage as a continuous connection.
* **facebook** uses fbchat-v2 2.4.2 with Playwright 1.66.1 in facebook-env and the pinned helper at facebook-env/bridge-updated. With Go 1.26.12 on PATH, run `venv/bin/python build_messenger.py` beside messenger_store.go. The builder tests the upstream bridge package and installs the binary atomically. The binary distributed with fbchat-v2 2.4.2 bundles an August dependency that gets HTTP 404 during device registration. The builder pins mautrix/meta v0.2612.0. The Go adapter explicitly rejects unsupported WhatsApp-only WASA store calls. WhatsApp is collected independently from its desktop database. Start `facebook-env/bin/python facebook_session.py --login` in the Mac desktop session. Only the dedicated Chrome profile is used. The first successful sign-in binds the owner. The listener requires both ordinary and encrypted connectivity. Its scan is a heartbeat. It cannot certify historical coverage. Only selected event metadata goes into the local retry queue. Event IDs deduplicate retries in Neon. Sender names are unavailable on some events.
* **Verification** on 22 December NZ time found Apple and call checkpoints, five HA feeds, local Chrome and foreground samples in Neon. Signal succeeded before clamshell sleep and later failed while locked. Messenger completed its encrypted handshake at 20:06 and recorded an outgoing message at 20:35. WhatsApp loaded six direct messages, replayed without duplicates, and completed its scheduled scan. Strava needs enrolment and Discord needs an export. Check collector.health for current state before using any of these sources. No unattended 05:45 run has been observed yet.

### Closed-lid operation

Run `venv/bin/python install_remote_screen.py` in ~/.pqm-activity with remote_screen.m and Xcode Command Line Tools installed. The user LaunchAgent local.pqm.remote-screen creates a 1600?900 software display on AC power and releases it on battery. It uses private CoreGraphics classes that can change with macOS updates. It needs a logged-in user session. A reboot may require a local FileVault unlock. Screen lock, login and Keychain access controls still apply.

Check `system_profiler SPDisplaysDataType` for PQM Remote, `pmset -g log` for clamshell sleep and remote-screen.log for display registration. RustDesk can lose capture when the monitor changes. Use SSH for maintenance. To stop the display for this session, run `launchctl bootout gui/$(id -u)/local.pqm.remote-screen`. Stopping it with the lid closed can immediately put the Mac into dark wake.

### WeChat feasibility test

The optional PQM WeChat Probe runs for 15 minutes in a logged-in Mac session. It checks WeChat's Accessibility control identifiers and available field names. It reads neither text values nor titles. It reports local structural counts in ~/.pqm-activity/wechat-probe.json and has no database writer. An AX control identifier can describe a reusable UI widget. Do not use it as a provider message ID without validating its stability.

Build in ~/.pqm-activity using a private wechat-env with PyInstaller 6.22.3 and pyobjc-framework-ApplicationServices 13.1. Run `wechat-env/bin/python -m PyInstaller --windowed --name 'PQM WeChat Probe' --osx-bundle-identifier nz.corrin.pqm.wechatprobe wechat_probe.py`. Install the bundle from dist into /Applications and open it. Revoke Accessibility permission for the probe after testing.
