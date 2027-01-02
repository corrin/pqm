# PQM collector reliability checklist

Every morning, the 06:00 planner needs the previous Pacific/Auckland calendar day's records. The 07:30 PQM morning draft is the only notification channel. Keep one collection system. No dashboard, parallel collector, separate alerts or historical backfill project. The Office MacBook is the unattended monitor. Test user activity from other devices.

## Cross-device acceptance

For every source, compare a known phone event and a known desktop event where supported. Include activity with no Chrome visit, delayed sync and events visible to multiple collectors. Check native IDs and timestamps against reconstruction and planner events. Leave unknown coverage open. Verify YouTube playback separately from watch-page visits, video runtime and tab duration.

### 30 December cross-device audit

* Device attribution replay matched 6,461 unique visits across 16 Auckland days. All 90 iPhone visits carried the phone label in both reconstruction and planner events. Of 4,020 synced visits, 3,102 matched the originating workstation. The remaining 918 included 17 visits with no matching Chrome device name. The checks establish delivery of recorded visits. They cannot measure phone visits that never synced.

* Chrome history from 15 through 30 December yielded 6,409 distinct visits. [verify_web.sql](verify_web.sql) found each ID once in reconstruction and once in planner events. Six visits arrived via sync before Windows uploaded them. The Auckland day held 125 distinct visits both before and after that upload.
* In the initial comparison, Windows Default had 2,327 HTTP(S) visits missing from the Mac's synced history. All reached Neon via the workstation. Chrome Sync alone leaves gaps. No browser records were available for 18 December. Device use that day is unknown.
* Claude Recents showed two ordinary chats and three scheduled entries today. One chat contained the automated review. All three personal prompt texts in the other matched the stored turns after scrolling to load the earliest turn and normalising punctuation and spacing. Three distinct message IDs reached planner events and all three had replies in reconstruction. Phone-only, Project and Duet coverage remain unverified.

## Work in order

The goal is that new activity from every source arrives by itself, hourly or faster, on a Mac nobody touches. A source is done when a known phone message or activity arrives exactly once, it catches up after a restart and a network cut, and it stays green through repeated triggered runs. [Trigger every test](AGENTS.md#test-by-triggering-timers-never-by-waiting). Never drop a source to turn the list green. This is the only list of open collector work. Tick an item when its check passes.

### Keep what works running

- [ ] 1. **Neon allowance.** The free plan stops the database at 100 CU-hours a month, and each write keeps it awake for five minutes. On 2 January the month's rate would have used it up around 21 January. Jobs on the Mac share two upload times an hour and retry less often. Trigger one full set of runs, measure the compute it uses and multiply by the runs in a month.
- [x] 2. **WeChat About window.** On 2 January the collector closed it and kept the chats open.
- [ ] 3. **Strava.** Its login is a session cookie, and each Chrome restart on the Mac deleted it. With Continue where you left off turned on, Strava's session cookies lasted through a restart on 2 January. The account owner signs in once. Then trigger it, restart and trigger it again, three times in a row. Close Chrome with a terminate signal in one of them, as the midnight restart does.
- [ ] 4. **Claude Web.** The [hourly reader](collector_setup.md#claude-account-sync) works, and its Chrome timer started it on 2 January. Confirm a phone-only send, a Project chat, a Duet chat and a changed old chat arrive.

### Build what is missing

- [ ] 5. **Gmail.** The main mailbox is read hourly. On 2 January its message IDs matched the stored ones for five days, and it recovered 110 messages that the daily ChatGPT task had missed on 25 and 27 December. The second mailbox still uses that task, which PQM cannot run on demand. The collector supports a second account. Corrin needs to sign in to it once, then remove the daily receipt from `integration_health.sql` and stop the daily task.
- [ ] 6. **WeChat messages.** The [reader](wechat_spike.md#reader-design-2-january-2027) runs every half hour. Compare a day with the phone and test recovery after downtime.
- [ ] 7. **Discord.** Nothing live collects it. Build an hourly reader through the signed-in Chrome and prove it with a phone message. Automated reading risks an account ban, which the account owner must accept first. The importer reads a one-off data package. Keep the gap red until the reader works.
- [ ] 8. **Signal.** The [reader](collector_setup.md#signal) connects at intervals. Keep it connected, save messages on the Mac as they arrive and upload them at the shared times.

### Prove it unattended

- [ ] 9. **WhatsApp.** Checks succeed but have found no messages. Prove it with a phone message.
- [ ] 10. **Restart.** On 2 January the Mac restarted with nobody touching it. It signed in, opened the Keychain and reopened the apps, and every source reported within two minutes with its earlier result. The midnight restart is on. Trigger it and confirm the same, because it uses `shutdown` instead of a normal restart. Its trigger needs the Mac password, so first add one that works over SSH.
- [ ] 11. **Network cut.** Disconnect, trigger every source so each one fails, reconnect and trigger them again. Every source must catch up with no gaps or repeats.
- [ ] 12. **Repeated runs.** Trigger every source and the restart several times in a row. Every source stays green with no gaps or repeats. Then finish the setup guide.
- [ ] 13. **Claude Code and Codex.** On 2 January every message in the Windows and WSL logs since 15 December was in Neon, after an hourly check of the logs recovered five that the hooks had missed. Add the other computers.

### Smaller open checks

- [ ] **Google Contacts and Calendar.** Google returned all 22 contact cards from the initial imports. Confirm a fresh automatic write on an unattended run. Check remaining iCloud cards and the apps' defaults before retiring iCloud Contacts. Keep uncertain matches separate.
- [ ] **ChatGPT.** Verify a known phone-only send. Reconcile the 48 remaining untimed legacy entries. Check automation, archived chats and edited branches against independent account evidence. Run verify_chatgpt.sql to compare timed turns with planner and reconstruction events.

Moving the database off Neon to a self-hosted one is a separate task.

Checks on 30 December 2026 cover the 29 December Auckland day. Counts refer to records in the planner input unless otherwise stated. A matching day does not establish unattended access.

Use normal Chrome. Close the windows created for collection. Record permission failures in the scheduled user session separately from interactive tests.

## Prove every input works

Run the ordinary collection path now for each row. Mark each cell with a dated pass or the specific failure. A dash means unverified. Record counts or other evidence without private content. Earlier successful scans alone do not complete these tests.

| Input | Normal | Desktop locked | Collector restarted | Reboot then login |
|---|---|---|---|---|
| Claude Web | 2 Jan. The account listed 262 chats. 371 turns from the 29 changed since 15 December were read, none unreadable and none duplicated. | — | 2 Jan. Extension reload read the account again. | — |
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
| Signal | 43 stored records. Receives through signal-cli from 1 January. Coverage unverified. | — | — | — |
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
