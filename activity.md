# PQM Collector

The signed app in /Applications runs as the logged-in Mac user. The only login item is ~/Library/LaunchAgents/local.pqm.collector.plist. Keep ~/.pqm-activity private. config.json contains computer and the Neon chat_writer connection string. Set its mode to 0600. Never put profiles, keys, logs, message content or exports in Git.

Apply activity.sql after chatlog.sql, then events.sql after collector.sql and before live.sql. The writer has execute access to the ingestion functions. Use collector.health to check the latest attempt and last success independently. Each message key includes the app, account, conversation and message IDs. Missing conversation IDs remain null. Only a unique Address Book record ID for an observed handle can supply a contact label. Labels are untrusted data.

Read activity.events in order by at and id. day_input includes the same events for a New Zealand calendar day. Browser facts carry the machine, profile, visit and URL row IDs and site domain. No page titles, paths or queries are uploaded.

## Mac installation

Build in a private virtual environment on the Mac with Python 3.13, signal-export 3.9.4, pytypedstream 0.1.0, pyobjc-framework-Security and pyobjc-framework-ApplicationServices 13.1, httpx 0.29.0, fbchat-v2 2.4.2, Playwright 1.66.1 and PyInstaller 6.22.3. Stage the pinned strava-sync checkout, Messenger helper and compiled pqm-display in ~/.pqm-activity as specified in CONTRACT.md.

    python -m PyInstaller 'PQM Collector.spec'
    codesign --force --sign "$IDENTITY" --timestamp=none 'dist/PQM Collector.app'
    codesign --verify --deep --strict 'dist/PQM Collector.app'

Install the signed bundle under /Applications. Preserve its Apple signing identity and bundle identifier on every build. Run python install_mac_collector.py as the logged-in user. It registers the app as the native Strava host and starts the LaunchAgent.

Messages and calls require Full Disk Access. Allow Local Network for Home Assistant. Grant Contacts for address resolution and Accessibility for WeChat inspection. Select Always Allow for PQM Collector when authorizing Signal Safe Storage. Check runs.log for counts and failures. The scheduled Signal reader requests noninteractive access.

    open -n '/Applications/PQM Collector.app' --args --permissions
    tail -12 ~/.pqm-activity/runs.log

Apple Messages excludes reactions and system events. Signal includes incoming and outgoing records. Timed Signal messages can leave metadata after deletion. Calls include provider, type, participant, originating and answered flags and duration. Run the app binary with --send --backfill after syncing older data.
