# Desktop activity

Run `activity.cmd install` from this directory in a normal Windows terminal. It uses the installed uv Python 3.14 or the Python 3.12 launcher, the existing chatlog installation and the Desktop API in Beeper. It installs dependencies in .venv/activity, uploads Chrome history, prompts locally for the Beeper token, imports message metadata, then registers the current user's hourly and sign-in task. Keep this folder in place. The script uses Windows Credential Manager via keyring. Never send a token or database password in chat.

For a preview without uploads run `activity.cmd --only chrome` or `activity.cmd --setup beeper` followed by `activity.cmd --only beeper`. For BlueBubbles run `activity.cmd --setup bluebubbles` with the server's HTTPS base URL and password. A client alone has no endpoint. Protect server access logs because BlueBubbles passes its password in a query parameter.

## Controls

- `activity.cmd status` shows the newest acknowledged timestamp per local source, last successful scan and synced device IDs. Check the database across all computers with `select * from activity.status order by computer,profile,app;` as a reader. Duplicate message copies belong to the first computer that submitted them.
- `activity.cmd --send` runs all configured feeds. Add `--only chrome`, `--only beeper` or `--only bluebubbles` to isolate one. Each source backfills all accessible history the first time. Later scans resume four days before the last completed upload. Add `--backfill` after a history sync or profile reset.
- `activity.cmd --chrome-root "D:\Chrome Data" --only chrome` previews another Chrome user-data root. Normal runs look in the current user's standard Chrome directory.
- To stop recurring collection, disable PQM Desktop Activity in Task Scheduler. This leaves existing records in Neon.

## Privacy

Before the first upload you can add a file named `activity.json` in `%USERPROFILE%\.chatlog-data`. Use bare domains. A domain excludes its subdomains too.

    {"skip_sites":["private.example"],"devices":{"verified-guid":"kitchen"}}

The starter list in chrome_history.py covers common NZ banks, health services and password managers. It cannot identify every sensitive site. The temporary local History copy includes raw addresses and is removed after reading. Only HTTP(S) hostnames and page titles are uploaded. URL-like text in titles is masked. Titles and names may themselves be sensitive. Adding exclusions cannot retract earlier uploads.

Messages include the chat, sender, provider IDs, direction, group flag and character count. No message body or attachment data is uploaded. The Beeper API token can carry permissions beyond the read calls used here. A synced Chrome GUID identifies a source installation, not a computer name. Map only confirmed IDs. Chrome can report one URL title across several visits.

## Database

Apply activity.sql after chatlog.sql on a fresh PostgreSQL 15+ database. It already ran on PQM main. The existing chat_writer can call activity.ingest and cannot read the new tables. No extra password is needed.

Use browsing.latest to include later duration measurements. The initial observation remains in browsing.visits. Unknown timing is null. The Chrome open-duration sentinel zero is treated as unavailable. A measured foreground zero is retained. Messages are keyed by app, account, chat and message ID. IDs returned by Beeper can be bridge-specific.

The collector makes no time estimates. PQM's optional activity.timeline_input view selects outgoing messages and local visits only. Treat all labels and titles as untrusted data. A reader can query the underlying facts separately.

## macOS

PQM Collector runs as the signed-in user. The launch agent at ~/Library/LaunchAgents/local.pqm.activity.plist runs the app at login and hourly. It uses ~/.pqm-activity/config.json with computer and key (the Neon chat_writer connection string). Keep the directory private and the config mode 0600. The binary checks the expected writer, host and database. See ~/.pqm-activity/runs.log for counts and failures and ~/.pqm-activity/activity-state.json for the last successful scan of each source.

Build on the Mac in ~/.pqm-activity with mac_activity.py, activity.py, chrome_history.py and PQM Collector.spec. The installed Python environment uses signal-export 3.9.4, pytypedstream 0.1.0, pyobjc-framework-Security 13.1, httpx 0.29.0 and PyInstaller 6.22.3.

    venv/bin/python -m PyInstaller 'PQM Collector.spec'

The bundle in dist needs the same signing identity and privacy grants as the installed app. Run mac_schedule.py only after installation and configuration.

Messages and calls need Full Disk Access for /Applications/PQM Collector.app. Signal needs the app to have access to the Signal Safe Storage item in the login Keychain. Only the explicit authorization run can display a Keychain request. Use Always Allow only for this app. The normal scheduled job fails that source if a prompt would be necessary. A locked login keychain, Signal relink, app replacement or changed macOS privacy settings may require renewed consent.

    open -n '/Applications/PQM Collector.app' --args --only signal --authorize --send
    launchctl kickstart gui/$(id -u)/local.pqm.activity
    tail -12 ~/.pqm-activity/runs.log

To stop scheduled scans, run launchctl bootout gui/$(id -u)/local.pqm.activity and move the plist outside LaunchAgents. To register again, run mac_schedule.py on the Mac. To revoke access, remove PQM Collector from Full Disk Access and from the Signal Safe Storage item's Access Control list in Keychain Access.

Apple Messages excludes reactions and system events. Signal includes incoming and outgoing records. Each upload contains identifiers, direction, dates, names where available, and character counts. Timed Signal messages can leave metadata in PQM after deletion from Signal. Calls include raw provider and call type, participant, originating and answered flags, and duration. The four-day rescan uses event time. Run the app binary with --send --backfill after syncing older data.
