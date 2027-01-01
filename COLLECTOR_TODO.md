# PQM collector reliability checklist

Every morning, the 06:00 planner needs the previous Pacific/Auckland calendar day's records. The 07:30 PQM morning draft is the only notification channel. Keep one collection system. No dashboard, parallel collector, separate alerts or historical backfill project. The Office MacBook is the unattended monitor. Test user activity from other devices.

## Cross-device acceptance

For every source, compare a known phone event and a known desktop event where supported. Include activity with no Chrome visit, delayed sync and events visible to multiple collectors. Check native IDs and timestamps against reconstruction and planner events. Leave unknown coverage open. Verify YouTube playback separately from watch-page visits, video runtime and tab duration.

### 30 December cross-device audit

* Device attribution replay matched 6,461 unique visits across 16 Auckland days. All 90 iPhone visits carried the phone label in both reconstruction and planner events. Of 4,020 synced visits, 3,102 matched the originating workstation. The remaining 918 included 17 visits with no matching Chrome device name. The checks establish delivery of recorded visits. They cannot measure phone visits that never synced.

* Chrome history from 15 through 30 December yielded 6,409 distinct visits. [verify_web.sql](verify_web.sql) found each ID once in reconstruction and once in planner events. Six visits arrived via sync before Windows uploaded them. The Auckland day held 125 distinct visits both before and after that upload.
* In the initial comparison, Windows Default had 2,327 HTTP(S) visits missing from the Mac's synced history. All reached Neon via the workstation. Chrome Sync alone leaves gaps. No browser records were available for 18 December. Device use that day is unknown.
* Claude Recents showed two ordinary chats and three scheduled entries today. One chat contained the automated review. All three personal prompt texts in the other matched the stored turns after scrolling to load the earliest turn and normalising punctuation and spacing. Three distinct message IDs reached planner events and all three had replies in reconstruction. Phone-only, Project and Duet coverage remain unverified.

## Fix these first

- [ ] **Google Contacts and Calendar** — Google returned all 22 contact cards from the initial imports. The collector targets the personal account explicitly. Confirm a fresh automatic write on an unattended run. Check remaining iCloud cards and the apps' defaults before retiring iCloud Contacts. Keep uncertain matches separate.

Checks on 30 December 2026 cover the 29 December Auckland day. Counts refer to records in the planner input unless otherwise stated. A matching day does not establish unattended access.

- [ ] **Claude Web** — Reload PQM Collector in `chrome://extensions` on the Mac to load extension 1.1.0. Run `pqm_collector.py --claude-review` for one day with the Mac locked. Verify the 05:12 account export against Projects, Duet and older threads revisited that day. Compare individual user turns against known conversations. Keep inaccessible conversations red.
- [ ] **ChatGPT** Verify a known phone-only send. Reconcile the 48 remaining untimed legacy entries. Check automation, archived chats and edited branches against independent account evidence. Run verify_chatgpt.sql to compare timed turns with planner and reconstruction events.
- [ ] **Strava** The 1 January 05:05 run reported SignIn. Check the next scheduled run, then confirm a scheduled delivery after restarting Chrome. Two manual runs of the extension in normal Chrome matched both workouts since the cutoff. Each appeared once in the planner input.
- [ ] **WeChat** — [Mac spike](wechat_spike.md). Verify delivery of a known phone message, stable IDs, timestamps, direction and recovery across downtime before enabling ingestion.
- [ ] **Discord export** — No archive was available. Verify what the existing importer covers and establish whether supported daily delivery is possible. A manually supplied archive of sent messages cannot establish continuous coverage. Keep the gap red.
- [ ] **Signal** — The [reader](collector_setup.md#signal) uses a saved database key and passes its fixtures. It is installed on the Mac. Run `signal_key_setup.py` with someone at the Mac to approve its Keychain prompt. Verify one known phone message and one sent message in Neon, a replay without duplicates, and a run with the Mac locked. Keep the gap red until then.

Use normal Chrome. Close the windows created for collection. Record permission failures in the scheduled user session separately from interactive tests.

## Prove every input works

Run the ordinary collection path now for each row. Mark each cell with a dated pass or the specific failure. A dash means unverified. Record counts or other evidence without private content. Earlier successful scans alone do not complete these tests.

| Input | Normal | Desktop locked | Collector restarted | Reboot then login |
|---|---|---|---|---|
| Claude Web | 29 Dec had 3 automated prompts. On 30 Dec, 3 personal turns matched 3 replies and 2 Chrome visits. | — | 30 Dec Composer check passed. History still partial. | — |
| ChatGPT | 30 Dec. 416 timed turns across 68 chats reached both downstream paths. 197 lacked a same-day Chrome visit. A second run reprocessed 67 turns from 12 chats with no duplicates. | 31 Dec 06:23. Native status and Neon agree on 67 turns from 12 selected chats, none pending locally. | — | — |
| Strava | 452 listed, 2 since cutoff. Both dates and durations matched. None on 29 Dec. | 31 Dec 05:05. Neon recorded 2 samples from strava-chrome. | — | — |
| WeChat | Imported direct and group texts matched Chat History with per-message minutes. Two passes matched four incoming labels. Stable sender and message IDs unresolved. | Locked delivery unverified. | 31 Dec saved account resumed on unlocked desktop. | Verify new phone messages after import. |
| Discord export | Archive missing. | — | — | — |
| Claude Code | 5 prompts and 5 outcomes. Local source files unavailable for comparison. | — | — | — |
| Codex | 516 prompts and 234 outcomes. Local parser returned 470 prompts. Unresolved discrepancy. | — | — | — |
| Chrome, all enrolled profiles | 30 Dec. Five sync origins supplied 3,968 eligible visits since cutoff. 3,085 matched direct visits and 883 added evidence. The 5,526 workstation and 3,968 synced records matched Neon on IDs, times, duration fields, chat provider and title hashes. | — | Restart and replay matched. All three YouTube videos appeared once each in day_input events. | — |
| Gmail, all enrolled accounts | 110 + 3 message IDs and timestamps matched. | — | — | — |
| SMS / iMessage / RCS | 12 SMS IDs matched. No iMessage or RCS in the local day. | — | 30 Dec passed after Full Disk Access approval and restart. | — |
| Phone | 4 call IDs, directions, durations and contact labels matched. | — | 30 Dec passed after Full Disk Access approval and restart. | — |
| WhatsApp | 0 eligible records locally and in PQM. Linked phone unverified. | — | 30 Dec Desktop read passed. | — |
| Facebook Messenger | [31 Dec deployment](facebook_spike.md). Four direct chats enrolled. Six messages added. All 52 stored events reached both day inputs exactly once. Incoming and outgoing holdouts passed. | Verify hourly delivery of a fresh phone message while locked. | Check new threads and groups. | Compare delayed arrivals with the next export. |
| Signal | 43 stored records. Reader is installed and awaits its key. Coverage unverified. | — | — | — |
| Contacts | 4 of 4 call labels matched. | — | 30 Dec passed after Full Disk Access approval and restart. | — |
| Home Assistant, all enrolled sensors | All 6 sources matched, 80 observation timestamps. | — | — | — |
| Windows foreground | Verify Windows spans alone. Exclude all monitoring Mac samples. | — | — | — |

- [ ] Compare source IDs, counts and timestamps with stored records and the resulting timeline or planner input. Verify both sides of local midnight and a genuinely quiet day. Check WhatsApp against the linked phone and Messenger against known messages. A live listener or empty local database cannot prove completeness.
- [ ] Test records created during downtime. Verify automatic startup, retries, delayed sync and delivery exactly once before planning. Test late login after a missed collection slot. Record any login or unlock dependency.
- [ ] Fix each failure at its source, rerun the failed case and verify normal operation again. Commit each tested milestone separately and update this checklist.

## Verify the morning draft

- [x] Deploy the integration status line and test green, simultaneous failures and rejected chat submissions in SQL fixtures. Verify the signed Mac job fails on a partial Claude receipt.
- [ ] Exercise the actual draft path with one failure, several failures, stale or missing inputs, partial delivery, a missing planner run and Neon unavailable. Confirm the first line is red and names every known affected integration. Ensure an older success cannot mask a new failure.
- [ ] Confirm a complete run produces one green first line. Verify the draft arrives through the existing morning routine. Keep unresolved inputs in scope.
