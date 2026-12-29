# PQM collector reliability checklist

Every morning, the 06:00 planner needs the previous Pacific/Auckland calendar day's records. The 07:30 PQM morning draft is the only notification channel. Keep one collection system. No dashboard, parallel collector, separate alerts or historical backfill project. Mac app usage is out of scope.

## Fix these first

Baseline from the 29 December 2026 reruns for 28 December. Recheck live state before resuming. These are open until verified against source records.

- [ ] **Claude Web** — The signed Mac review returned zero turns with partial coverage. Test direct access in the signed-in browser, including Projects, Duet and older threads revisited that day. Compare individual user turns against known conversations. Keep inaccessible conversations red.
- [ ] **ChatGPT** — The cloud task lacked full history and returned 14 excerpts. PQM retained the earlier 16. Test direct access in the signed-in browser. Check the native conversation list and Chrome IDs, including reopened threads. Verify full user turns reach Neon and the planner without duplicates or lost evidence.
- [ ] **Strava** — The interactive login reached the dashboard but the background session expired. Verify the existing Chrome extension in the kitchen Mac's regular profile, enrol the correct athlete if needed and compare a scheduled sync with known workouts. Repeat after Chrome restarts.
- [ ] **WeChat** — The Mac probe saw no message rows. Retest with a conversation visible. Verify stable message IDs, timestamps and usable history. The current probe only inspects controls. If the app cannot supply history, document the limitation and evaluate supported access before proposing a scope change.
- [ ] **Discord export** — No archive was available. Verify what the existing importer covers and establish whether supported daily delivery is possible. A manually supplied archive of sent messages cannot establish continuous coverage. Keep the gap red.

Only involve the user where sign-in, enrolment, permissions, disruptive testing or a scope decision actually requires them. Reuse browser windows, omit `--new-window` and close only verified PQM test tabs.

## Prove every input works

Run the ordinary collection path now for each row. Mark each cell with a dated pass or the specific failure. A dash means unverified. Record counts or other evidence without private content. Earlier successful scans alone do not complete these tests.

| Input | Normal | Desktop locked | Collector restarted | Reboot then login |
|---|---|---|---|---|
| Claude Web | — | — | — | — |
| ChatGPT | — | — | — | — |
| Strava | — | — | — | — |
| WeChat | — | — | — | — |
| Discord export | — | — | — | — |
| Claude Code | — | — | — | — |
| Codex | — | — | — | — |
| Chrome, all six enrolled profiles | — | — | — | — |
| Gmail, all enrolled accounts | — | — | — | — |
| SMS / iMessage / RCS | — | — | — | — |
| Phone | — | — | — | — |
| WhatsApp | — | — | — | — |
| Facebook Messenger | — | — | — | — |
| Signal | — | — | — | — |
| Contacts | — | — | — | — |
| Home Assistant, all enrolled sensors | — | — | — | — |
| Windows foreground | — | — | — | — |

- [ ] Compare source IDs, counts and timestamps with stored records and the resulting timeline or planner input. Verify both sides of local midnight and a genuinely quiet day. Check WhatsApp against the linked phone and Messenger against known messages. A live listener or empty local database cannot prove completeness.
- [ ] Test records created during downtime. Verify automatic startup, retries, delayed sync and delivery exactly once before planning. Test late login after a missed collection slot. Record any login or unlock dependency.
- [ ] Fix each failure at its source, rerun the failed case and verify normal operation again. Commit each tested milestone separately and update this checklist.

## Verify the morning draft

- [x] Deploy the integration status line and test green, simultaneous failures and rejected chat submissions in SQL fixtures. Verify the signed Mac job fails on a partial Claude receipt.
- [ ] Exercise the actual draft path with one failure, several failures, stale or missing inputs, partial delivery, a missing planner run and Neon unavailable. Confirm the first line is red and names every known affected integration. Ensure an older success cannot mask a new failure.
- [ ] Confirm a complete run produces one green first line. Verify the draft arrives through the existing morning routine. Keep unresolved inputs in scope.
