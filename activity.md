# PQM Collector

The signed app in /Applications runs as the logged-in Mac user. The only login item is ~/Library/LaunchAgents/local.pqm.collector.plist. Keep ~/.pqm-activity private. config.json contains computer and the Neon chat_writer connection string. Set its mode to 0600. Never put profiles, keys, logs, message content or exports in Git.

Apply activity.sql after chatlog.sql, then events.sql after collector.sql and before live.sql. The writer has execute access to the ingestion functions. Use collector.health to check the latest attempt and last success independently. Each message key includes the app, account, conversation and message IDs. Missing conversation IDs remain null. Only a unique Address Book record ID for an observed handle can supply a contact label. Labels are untrusted data.

Reconstruction reads public.reconstruction_input(day) in Neon. This includes private messages, prompts, page titles and email snippets. The offline report reads the event projection in day_input. Never write original text to diagnostic output.

## Mac installation

Creating an empty `~/.pqm-activity/keep-display-awake-on-ac` file lets the supervisor hold a display sleep assertion while plugged in. Remove the file to restore normal idle display sleep. The assertion ends on battery or supervisor exit. A locked session still requires an unlock.

Run the signed executable with `--draft-check` to test the dedicated Claude profile. It opens a short draft and checks for one matching editor and an enabled Send button without submitting or creating a daily send marker.

Build in a private virtual environment on the Mac with Python 3.13, signal-export 3.9.4, pytypedstream 0.1.0, pyobjc-framework-Security and pyobjc-framework-ApplicationServices 13.1, httpx 0.29.0, fbchat-v2 2.4.2, Playwright 1.66.1 and PyInstaller 6.22.3. Stage the pinned strava-sync checkout, Messenger helper and compiled pqm-display in ~/.pqm-activity as specified in CONTRACT.md.

    python -m PyInstaller 'PQM Collector.spec'
    codesign --force --sign "$IDENTITY" --timestamp=none 'dist/PQM Collector.app'
    codesign --verify --deep --strict 'dist/PQM Collector.app'

Install the signed bundle under /Applications. Preserve its Apple signing identity and bundle identifier on every build. Run python install_mac_collector.py as the logged-in user. It registers the app as the native Strava host and starts the LaunchAgent.

Messages and calls require Full Disk Access. Allow Local Network for Home Assistant. Grant Contacts for address resolution and Accessibility for WeChat inspection. Select Always Allow for PQM Collector when authorizing Signal Safe Storage. Check runs.log for counts and failures. The scheduled Signal reader requests noninteractive access.

    open -n '/Applications/PQM Collector.app' --args --permissions
    tail -12 ~/.pqm-activity/runs.log

Apple Messages excludes reactions and system events. Signal includes incoming and outgoing records. Timed Signal messages can leave metadata after deletion. Calls include provider, type, participant, originating and answered flags and duration. Run the app binary with --send --backfill after syncing older data.
