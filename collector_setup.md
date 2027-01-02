# Running PQM Collector

The Office MacBook is a dedicated monitor. It reads activity from other devices through account history, linked apps and Chrome Sync. Its own windows and app usage are automation.

`pqm_collector.py` supervises the child processes on Linux and macOS.
The Office MacBook runs the Python supervisor through launchd. Windows Task Scheduler
continues to run `collector.py` and `foreground.py` directly.

## Dedicated monitor

Install Snappy development headers on the monitor (`brew install snappy` on macOS or `libsnappy-dev` on Debian). Install `dfindexeddb==20260210` and `protobuf==7.37.1` into the supervisor's Python environment. With Homebrew, set `CPLUS_INCLUDE_PATH="$(brew --prefix)/include"` and `LIBRARY_PATH="$(brew --prefix)/lib"` for the pip install. Workstations only need the standard library for Chrome device registration.

Deploy the tables and registration function in collector.sql before switching the user_screen view. Run the collector on each workstation and the monitor to populate collector.chrome_devices before enabling device-based matching on an existing installation. Each hourly job refreshes the mappings. The monitor reads Chrome's DeviceInfo records without opening another browser or locking the database. Keep history sync enabled on each device. Missing device names leave the visit under its hashed origin until Chrome supplies the mapping.

Set `"monitor_only": true` in the server's private collector.json and omit foreground from its jobs. Keep the existing enrolled Google account and ordinary Chrome profile. Register its collector-id once in `collector.monitors(machine)` after applying collector.sql. Keep this ID across deployments. Leave monitor_only unset on workstations. Use one sync reader per account.

The monitor scans synced visits, while workstations send their own local visits. Check `collector.health` for scan attempts and `collector.user_screen` for merged user evidence. A fresh scan can read stale sync data. Compare known remote activity before declaring coverage. Check that the server's local visits and app samples are absent. Verify the full events array in day_input because its visits summary groups visits by site and minute.

### Verify browsing history

Each profile starts with all retained visits since 15 December 2026 NZ time. Subsequent hourly scans query the last 48 hours and any newly inserted older visits, including delayed phone sync. After longer downtime the window extends to the previous successful scan. Neon keeps earlier records. The collector still snapshots the SQLite file before querying it.

The private per-profile checkpoint records the last acknowledged end time and highest local visit ID. A change of machine, owner, monitor role or History file identity triggers a fresh scan. A failed batch or scan receipt leaves the checkpoint unchanged. For a full replay remove the corresponding `chrome-<profile hash>.json` checkpoint while the job is idle.

Compare each enrolled Chrome History database with its raw rows in `collector.screen`. Check individual visit IDs, exact timestamps, domains and duration fields. Count exclusions by URL scheme. On the monitor check only visits with a sync origin. On workstations check local visits. Repeat after a late upload. Direct uploads may replace synced evidence IDs while the number of visits stays constant.

Run [verify_web.sql](verify_web.sql) in Neon to check the merged timeline against reconstruction and planner events for each Auckland day. A mismatch means an ID is missing or repeated in at least one stage. Zero mismatches verifies delivery from the merged view onward. It cannot detect missing source history. Check a known remote visit and the service's own history separately.

## Chrome window lifecycle

Keep normal Chrome running for the extension alarms. Zero open windows is
the baseline on the monitoring Mac. Each browser job owns its temporary
window and leaves existing windows alone. Save results before closing the
last tab. Test from zero windows and with an unrelated window already open,
including timeouts. Quitting Chrome stops the extension workers.
The PQM Collector extension uses the background permission to keep the
Chrome profile available for alarms after the last window closes.

## Run any schedule now

Every schedule can be run on demand through the code its timer uses. Check the result in `collector.integration_status`: each source's `checked_at` must be later than the request.

| Schedule | Run it now |
|---|---|
| Everything on the Mac | `launchctl kill SIGUSR1 gui/$(id -u)/local.pqm.collector`. Within 15 seconds it checks the apps and starts activity, imports and collector. Chrome's own timers for Messenger, Claude, ChatGPT and Strava then fire 30 seconds later. `service.log` shows `run now`. |
| Windows collector | `Start-ScheduledTask "PQM collector"` |
| Midnight restart | `sudo launchctl kickstart system/local.nightly-restart`. It restarts the Mac only if `~/.pqm-activity/restart-nightly` exists. |
| Codex and Claude Code messages the hooks missed | `python ~/.chatlog/chatlog.py catch-up`, in Windows and in WSL |
| Claude cloud tasks | Run the task through the scheduled-task tool or its page on claude.ai |

A new schedule needs its row here before it is merged.

## Where failures are logged

Each line has the time, the source, the error type, any HTTP status and the source lines, innermost first. On the Mac the files are in `~/.pqm-activity`.

| Log | Covers |
|---|---|
| `service.log` | The supervisor, app checks and each job's exit code |
| `imports.log`, `collector.log`, `runs.log` | WhatsApp and WeChat, then Chrome history and Home Assistant, then texts, calls and Signal |
| `activity.log` | Contacts and reporting after texts and calls |
| `chrome.log` | Messenger, Claude, ChatGPT and Strava |

On Windows `collector.log` and `foreground.log` are in `~/.chatlog-data`. Claude Code and Codex hooks write failures to `errors.log` there.

## Running with nobody at the Mac

The Mac signs in by itself after a restart, which also opens the login Keychain if its password matches the Mac's. `mac_unattended.sh` turns off the screen lock, installs a midnight restart and stops the Keychain locking itself. Run `prepare` and, after the restart it does, `finish`. Both work over SSH. The restart stays inactive until `~/.pqm-activity/restart-nightly` exists. PQM wakes the screen whenever it finds it locked, which clears the lock because no password is required. Anyone at the Mac can use its accounts once this is done.

In Chrome on the Mac, set Settings, On startup to **Continue where you left off**. With any other choice Chrome deletes session cookies when it restarts, and Strava is signed out.

PQM logs each change of the Keychain state in `service.log`. While it is locked, PQM leaves Chrome closed and the morning status says so.

## ChatGPT account sync

The Mac runs PQM ChatGPT in the user's normal Chrome. A Chrome alarm runs hourly while Chrome is running. Startup, installation and clicking the extension also start a run. The native host exits when the run ends. No ChatGPT tab or separate listener is required.

1. Apply chat_sync.sql after the chat review and proposal schemas. Apply integration_health.sql for the morning check. Run test_chat_sync.sql as a single statement to verify enrichment, replay and planner input using a self-reverting fixture.
2. Keep chatgpt_native.py and chatgpt_chrome beside the other collector sources. Register the native host with the collector Python environment using `python chatgpt_native.py --install`. The Mac installer also registers it.
3. Check the signed-in account and enrolled Chrome Default profile. For a counts-only preview create an empty `chatgpt-preview` in the private PQM data directory. Load the chatgpt_chrome folder as an unpacked extension once. Preserve its manifest key so Chrome's native messaging origin stays stable. The first run requires at least two matching chat IDs in the account and synced Chrome history. Remove the preview marker after a successful preview and click PQM ChatGPT to ingest.
4. Inspect `chatgpt-status.json` for progress and `collector.health` for source `chatgpt-web`. A completed upload means that selected conversations were processed. Verify the day separately. The account hash and acknowledged conversation versions live in `chatgpt-sync.json` under the private data directory. Reload the extension after worker code changes. A wrong-account error requires checking the active account.

Chrome reads the active and archived listings in update order through the collection cutoff and pages through Projects. It passes only the selected branch's visible user and assistant text and metadata to the native host. Session credentials stay in the worker. The first run covers changes since 15 December 2026, then refetches chats that changed or were updated under two hours ago. A failed run uploads the chats it had read, and the next run carries on from there. PQM keeps original timestamps for Auckland days, screens sensitive text and preserves prior evidence on replay. It cannot recover deleted or temporary chats, unselected branches, unsupported non-text messages or inaccessible workspaces. Scheduled messages are filtered where identifiable. A reviewed purpose remains the authority for automation.

The scheduling and inventory design draws on [chatgpt-sync](https://github.com/benthamite/chatgpt-sync). The web interface is undocumented and can change. Check account eligibility and [OpenAI's terms](https://openai.com/policies/terms-of-use/) before deploying. The consumer terms restrict automated extraction.

## Claude account sync

The PQM Collector extension reads Claude with the account signed in to normal Chrome, hourly and whenever Chrome starts. No Claude tab is needed. `claude_native.py` uses the ChatGPT host logic and the same Neon function, so the steps above apply with `claude-preview`, `claude-status.json`, `claude-sync.json` and source `claude-web`.

It lists the chats of every organization and Project, newest first, then reads the ones whose update time changed or is under two hours old. Every branch counts, since an edited message was still sent. Each message is paired with its latest visible reply. Tool output, reasoning, attachments, messages with no text and scheduled tasks are left out. Incognito and deleted chats cannot be read.

One unreadable chat reports `ChatsUnreadable`, is tried again every hour and does not hold back the others. `SignIn` means Chrome is signed out of Claude. `HTTP403` means Claude's own browser check refused the request. Open claude.ai once in that Chrome. Never automate that check.

The design follows [claude-sync](https://github.com/benthamite/claude-sync). Anthropic documents no personal API for saved chats, so these addresses can change. Its [consumer terms](https://www.anthropic.com/legal/consumer-terms) restrict automated access. Keep the hourly interval and the pause between chats.

## Linux quick start

Use Python 3.12 or newer with IANA timezone data. From the checkout run

```sh
umask 077
python3 -m venv .venv/collector
.venv/collector/bin/python -m pip install httpx certifi
export PQM_DATA_DIR="$HOME/.pqm-activity"
mkdir -p "$PQM_DATA_DIR"
```

Keep the data directory outside the checkout. The default on Linux and macOS
is `~/.pqm-activity`. Windows defaults to `~/.chatlog-data`. An absolute
`PQM_DATA_DIR` selects a separate installation for the supervisor and children.
On Unix use directory mode 0700 and file mode 0600. These are plaintext
files. Protect the disk and backups. Keep private values out of command
arguments, shell startup files and service definitions.

* `profile.json` holds the enrolled database hostname and allowed recorder hosts.
  `database_host` is our own server and `neon_host` is Neon.
  See `profile.example.json`. The source checkout also accepts
  `private/profile.json` when using default paths without a runtime profile.
* `config.json` holds `computer` and `key`. The key is either the line from
  `setup.sh key add` ([server](server/README.md)) or the restricted
  chat_writer connection string for Neon and database neondb. Its host must
  match the profile. Nothing else differs between the two.
* `collector.json` selects jobs and sources. For Chrome, map each profile
  directory to its enrolled Google ID. The collector checks ownership
  against Local State. Linux defaults to `$XDG_CONFIG_HOME/google-chrome`
  or `~/.config/google-chrome`.
* `ha-endpoint` holds the Home Assistant endpoint for the recorder when
  configured. Enrolment markers and local queues live
  in the same private data directory.

Example for a Linux computer collecting Chrome history

```json
{
  "jobs": ["collector"],
  "profiles": {"Default": "replace-with-enrolled-google-id"},
  "check_hooks": false
}
```

Run the dependency check, then the service. The check lists enabled jobs.
It does not authenticate external accounts.

```sh
.venv/collector/bin/python pqm_collector.py --job check
.venv/collector/bin/python pqm_collector.py --serve
```

For a persistent user service use this command with absolute paths under
your session manager. Keep one supervisor per data directory. Restart it
after changing the job list. Logs are written under the job name in the
private directory. Time windows use Pacific/Auckland.

## Choosing sources

| Job | What it runs |
|---|---|
| collector | Chrome, configured recorder entities, queued foreground samples, Strava archive and optional coding hook checks |
| imports | Discord archive. macOS also reads linked WhatsApp and WeChat. |
| foreground | Active application sampling on macOS or an X11 desktop with xprop and a window manager publishing process IDs. Leave disabled on Wayland and headless hosts. |
| activity | macOS Messages, calls, Signal and contacts |
| display | Mac virtual display helper |

When `jobs` is absent the signed Mac build keeps its full schedule.
Linux starts the collector and includes imports when the Discord archive exists. Strava uses your Chrome extension or strava.zip.
Use an explicit list to control enrolment. A host may collect only a subset
of the sources expected by the whole deployment.

## Google Contacts

PQM Collector uses the Google People API. The same client and refresh token
survive application updates. Keep them outside the checkout and builds in
the private collector data directory. The contacts code runs on the
supervisor's Python interpreter. Install `google-auth-oauthlib==1.6.0`
and HTTPX in that environment.

The personal installation uses the existing Underway Google Cloud project
`underway-489907` (number `309024271174`) for the People, Gmail and Calendar
APIs. The WSL Underway frontend and backend use the same web client.
Use that web client and its registered callback for enrollment. Use production
publishing status for ongoing sync. Google's external testing mode expires
Contacts refresh tokens after seven days. See [Google's token expiration
rules](https://developers.google.com/identity/protocols/oauth2#expiration).

Set `google_contacts.account` in private `collector.json` to the
personal email and `google_contacts.collect_senders` to true. Remove the
Mac container setting at cutover. On the enrollment computer install
`python-dotenv` and the ngrok CLI. Set `UNDERWAY_ENV` to the existing
Underway backend .env path and ensure the Underway development tunnel
is stopped. Run
`python pqm_collector.py --contacts-authorize` once in the signed-in user's
desktop session. PQM Collector opens Chrome and hosts only the OAuth
callback while waiting for consent. The requested scopes cover account
identification, Contacts, Gmail read access and Calendar events. Enrollment
verifies a token refresh, account email and Google contact list before
saving `google-token.json`. A reported refresh grant deadline stops enrollment
and leaves the installed grant intact. The routine one-hour access token
expiry is handled automatically. When enrolling away from the monitor, transfer
that file over authenticated SSH to the monitor's private data directory
with mode 0600 and remove the staging copy after verification.
Scheduled jobs use that file
and report authentication errors without opening a browser.

For a verified batch, write owner-only `google-contacts-import.json` with
`account` and `cards`. Each card needs `first`, `last` and verified
`phones`, `emails`, `urls` or `messaging` pairs of service and username.
For an existing card specify its exact Google `resource` such as
`people/c123`. An edit appends missing identifiers and preserves unrelated
fields. Google checks the contact version during the update. A name alone
cannot target an edit.

Run the candidate from a staging directory before switching production.
Run `--contacts-preview`, inspect the fresh `google-contacts-status.json`,
then run `--contacts-sync` for a confirmed change. Check the saved fields
in Google Contacts. Start a fresh process and repeat the preview for zero
pending changes without consent. Remove the batch after verification.
Keep the running installation intact until a live write passes these checks.
The Mac installer checks connectivity before restarting the supervisor.

The Mac activity job checks direct Messenger and WhatsApp senders from
the project cutoff, then overlaps each run by 48 hours. Existing names
with unmatched identifiers require review. See `google-senders-status.json`
for counts within that window. A failed write leaves the checkpoint in
place. A Google contact resource ID identifies each uniquely matched
Messages or Calls handle. WeChat and Signal require verified identifiers.

## Gmail

Set `"gmail"` in private `collector.json` to a list of addresses. The first uses the [Google Contacts](#google-contacts) grant, which includes read-only Gmail. The hourly collector job lists mail since its last run plus 48 hours, then reads the headers and snippet of messages it hasn't stored. Drafts, spam and trash are left out. The first run reads everything since 15 December, which takes about six minutes. Progress is in `gmail-sync.json`, or `gmail-sync-ADDRESS.json` for an extra mailbox. Delete that file to read everything again. Stored messages are never duplicated.

Each further address needs its own grant, limited to reading mail. Prepare the enrollment computer as for Google Contacts, run `python pqm_collector.py --gmail-authorize ADDRESS`, then move `google-token-ADDRESS.json` to the monitor in the same way. A mailbox not on the list needs the daily task in `mail_collection.md`. If any mailbox fails, Gmail shows as failed and the others still sync.

## Signal

The Mac activity job receives messages with [signal-cli](https://github.com/AsamK/signal-cli),
linked to the phone as the device "PQM". It has no window, never uses Keychain
and keeps its keys in `signal-cli` in the private data directory. Signal Desktop
is not involved.

Install it with `brew install signal-cli`, then link it from a terminal. Scan the
QR code under Linked devices in Signal on the phone.

```
signal-cli --config ~/.pqm-activity/signal-cli link -n PQM
```

Signal delivers each message to a linked device once. Receive only through the
collector. It holds new messages in `signal-received.jsonl` and deletes that file
once Neon confirms the upload. Keep the `signal-cli` folder across upgrades. Linking brings no
older messages. `signal-chats.json` maps Signal IDs to chat IDs stored before
signal-cli, so those chats stay in one piece.

Each error leaves Signal red in the morning report and the checkpoint unchanged.

| Error | Cause |
|---|---|
| SignalCliMissing | signal-cli is not installed by Homebrew |
| SignalReceiveFailed | The phone removed the device, Signal is unreachable or signal-cli needs `brew upgrade` |
| TimeoutExpired | Receiving took over five minutes. The next run continues |
| PermissionError | Other accounts can read `signal-received.jsonl` |

After a failed upload the next run sends the waiting messages again with the same
message keys. Compare a known phone message to confirm delivery.

## Personal Messenger

Chrome schedules Messenger independently of the supervisor. Remove `facebook`
from explicit job lists. If a host has undelivered items in `facebook-pending.db`,
run `python facebook_feed.py` once before enrolment.

1. In ordinary Chrome, sign in at https://www.messenger.com/ and restore
   history there. The reader expects English labels and Auckland local time.
2. Use the secure storage ZIP and the existing numeric account identifier
   in `~/.pqm-activity/facebook-owner`. Pipe the JSON array from this query
   to `python messenger_sync.py --preview PATH_TO_ZIP` using the collector
   environment. Check the counts, then repeat with `--enroll`. This requires
   known messages from the same account to verify the owner and chat IDs.

   ```sql
   select json_agg(r) from (
     select account_id, chat_id, message_id, person_id, from_me,
            floor(extract(epoch from at))::bigint as sec
     from messages.sent_received where app='facebook' order by at
   ) r;
   ```

3. Run `python messenger_native.py --install` (included in the Mac installer).
   Load the adjacent `pqm_chrome` folder unpacked in that Chrome profile and
   keep developer mode on. Raise the manifest version with each change to the
   extension. The Mac installer reloads it. Restarting Chrome does not. The native host registration depends on the absolute folder path.
   Leave Chrome running in the background for hourly alarms.
4. Check Extension options and `~/.pqm-activity/messenger-status.json`.
   The two replay buttons test held-out messages without uploading. The private
   `messenger-sync.json` holds enrolment, message IDs, timestamps, text hashes
   and pending work. Keep this file across upgrades.

The reader opens its own popup and closes its tab on completion. It opens
a chat to read new messages, then marks it unread again if it was
unread. The sender may still see it as seen. `left_read` in
`messenger-status.json` counts chats it could not mark unread again.
It adds new chats and groups itself. An encrypted chat is added only when its
message times match one indexed thread and no other. Ambiguous sequences
require review. See [coverage and checks](facebook_spike.md).

## Morning report

The first line names each problem and its reason. Inspect the current reporting
day with `select * from collector.integration_status order by label`.
`stored` counts records for that Auckland day. A failed, missing, stale or
partial check leaves coverage unknown even if records exist. `checked_empty`
means the scan found no stored records within its scope. For example, the
WhatsApp check covers the linked desktop database. A hook check only
confirms that the hook is available. Contacts have no daily event count.

WeChat covers the messages that reached the Mac app. An inactive reader should report
`NoLiveFeed` when retired. To retire a single Chrome directory, record its
machine UUID and source in `collector.retired_profiles`. Preserve the scans.

Apply `integration_health.sql` to the deployment database. An empty
`collector.unused_sources` keeps all checks enabled. Only exclude a source
if nobody in this deployment collects it. For example, an installation
without Messages or phone calls can use

```sql
insert into collector.unused_sources(source) values ('apple'), ('calls')
on conflict do nothing;
```

Delete the corresponding row to require a source again. A missing heartbeat
still counts as a failure for every required source.
