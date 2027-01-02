# PQM

PQM Collector is the only PQM application on the collection server. Use its existing process and schedule for all integrations, including contacts and calendar. Do not create separate apps, permission helpers, launch agents or schedulers, even for a technical spike. Request any required access through PQM Collector itself.

Use the right tool for each job. Prefer established services and maintained third-party libraries. Before building a feature, check which existing tool owns the data or already provides the capability.

Make changes in the system of record through its supported interface. Maintain people and their service identities in Google Contacts, events in Google Calendar and tasks in Todoist. Verify changes at the source and through PQM's normal read path. Never create parallel records, identity mappings or workarounds in PQM to compensate for missing source data or access. If the source cannot be updated, report the specific blocker.

Use the personal Google account for contacts and calendar events. Prefer the Google APIs. When using Apple Contacts or Calendar, verify the destination account of the individual card or event before writing. A default affects new records only. Verify the saved result in Google itself. Preserve existing fields and leave ambiguous matches unresolved. Never use iCloud as a second master.

The Office MacBook is a dedicated collection server. Nobody uses it for personal work. Every collector must capture the user's activity across devices, including phones, the kitchen computer and other desktops. Prefer account history, linked-device sync or direct evidence from the originating device. Exclude the server's own windows, foreground samples and automated prompts from human activity. A successful local read cannot establish cross-device coverage. Verify known remote events through Neon and the planner, check replay for duplicates and report missing or unverified coverage.

## Collect forward, not from extracts

This repo syncs new activity into PQM as it happens, for years. Every source runs at least daily. Hourly is better, and a live stream is best where the source offers one. Each reader remembers where it stopped, catches up from there after an outage and stores each record once by its native ID.

An extract is an account export, a data package or an archive that is requested and downloaded. Loading one once to fill in history is fine. Never use extracts for ongoing collection.

## Design for a Mac nobody touches

Everything must survive a restart and run without anyone at the Mac. A step that needs a click, a password or an approval each time is a design fault. The one exception is signing in again when a service ends its session. A prompt on the Mac is a fault to trace to its cause, never something to ask the user to answer.

## Write code that is easy to debug

When something fails, the log must already say what failed, where and when. Record each caught exception with `log_failure` in `pqm_runtime.py`. It logs the type, HTTP status and source lines, and leaves out the message because that can hold private text. Never swallow an error or reduce it to a bare failure. Show a source that found nothing differently from one that failed.

## Test by triggering timers, never by waiting

Do all testing by triggering the timer yourself. Never wait an hour, a day or a night for a schedule to fire, and never leave a check for the next scheduled run. This covers restarts, logins that must last, recovery and repeated runs: trigger them back to back.

Every scheduled job needs a trigger that runs the same code as its schedule. The triggers are in [Run any schedule now](collector_setup.md#run-any-schedule-now). If one is missing or cannot be used, build it first.

## Access

PQM Collector and every child process run as the user and access the user's own data through their normal accounts, profiles and logins. This applies to every integration, including Codex, Claude, Messenger and Strava. Never create or use isolated accounts, browser profiles, copied sessions or fallback logins. Open ordinary windows as needed and close the windows you create.

Use the user's ordinary Chrome windows for browser access. PQM Collector and its children never read from or write to Keychain. They may ask macOS whether it is unlocked, because Chrome must not start while it is locked.

PQM and Underway share Google Cloud project `underway-489907`. Use that project for Contacts, Gmail and Calendar. Verify its project number against the enrolled client before making changes. Never provision a project per collector or per integration.

Use the Google People API directly for contacts. Scheduled runs must never launch consent or use macOS Contacts. Preserve the private Google client and refresh token across releases. Before switching production, verify a real contact edit, read it back from Google and replay across a restart without a prompt. Leave the running installation intact until that check succeeds.

Commit each completed milestone separately after running the relevant checks. Stage only files belonging to that milestone.
