# PQM Collector

The Office MacBook monitors other devices. Follow the [dedicated monitor setup](collector_setup.md#dedicated-monitor) and [cross-device acceptance checks](COLLECTOR_TODO.md#cross-device-acceptance) for every integration.

The Python supervisor runs as the logged-in Mac user. The only login item is ~/Library/LaunchAgents/local.pqm.collector.plist. Keep ~/.pqm-activity private. config.json contains computer and the Neon chat_writer connection string. Set its mode to 0600. Never put profiles, keys, logs, message content or exports in Git.

Apply activity.sql after chatlog.sql, then events.sql after collector.sql and before live.sql. The writer has execute access to the ingestion functions. Use collector.health to check the latest attempt and last success independently. Each message key includes the app, account, conversation and message IDs. Missing conversation IDs remain null. Only a unique Address Book record ID for an observed handle can supply a contact label. Labels are untrusted data.

Reconstruction reads public.reconstruction_input(day) in Neon. This includes private messages, prompts, page titles and email snippets. The offline report reads the event projection in day_input. Never write original text to diagnostic output.

## Mac installation

Creating an empty `~/.pqm-activity/keep-display-awake-on-ac` file lets the supervisor hold a display sleep assertion while plugged in. Remove the file to restore normal idle display sleep. The assertion ends on battery or supervisor exit. A locked session still requires an unlock.

Run `python pqm_collector.py --draft-check` to test Claude in normal Chrome. It opens a short draft and checks for one matching editor and an enabled Send button without submitting or creating a daily send marker.

Use Python 3.13 with pytypedstream, python-dotenv, PyObjC for ApplicationServices and Cocoa, certifi and httpx. Install signal-cli with Homebrew. Compile pqm-display as described in CONTRACT.md. Run `python install_mac_collector.py` as the logged-in user to register the Strava native host and start the LaunchAgent.

Messages and calls require Full Disk Access. Contacts provides address resolution and Accessibility supports WeChat and Chrome. Check runs.log for counts and failures. The collector does not query Keychain. Signal needs its database key in `~/.pqm-activity/.env`. See [Signal setup](collector_setup.md#signal).

Apple Messages excludes reactions and system events. Signal includes incoming and outgoing records. Timed Signal messages can leave metadata after deletion. Calls include provider, type, participant, originating and answered flags and duration. Run `python pqm_collector.py --send --backfill` after syncing older data.
