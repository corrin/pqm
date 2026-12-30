# Personal Facebook Messenger feasibility

## Standalone Messenger

On the Kitchen MacBook, [Messenger.com](https://www.messenger.com/) stayed
on its own origin after account selection. The same Chrome profile had an
already restored Facebook inbox, but the standalone site still requested
the Messenger PIN. Reopening the site preserved the account selection.
Do not assume a restored session on one origin restores the other.

The extension options offer independent checks for Facebook and Messenger.com.
Select the site with exactly one open tab showing an already read conversation.
The checks use the selected origin's own message index and report counts only.
The scheduled availability probe continues to target Facebook home.

### Live comparison after restoring Messenger.com

On the unlocked Mac the inbox showed 16 distinct thread links. The standalone
message store matched 55 of the 59 exported IDs and millisecond timestamps.
The four missing entries were three texts and one media record on 24 December,
all in one conversation. They were still absent after scrolling a different
conversation. The store grew from 479 to 494 distinct IDs during the checks.

The test used a single thread whose latest preview matched a known outgoing
message marked Seen. Its 25 exported IDs and timestamps were all in the
standalone index. The initial JavaScript check counted 15 labels, 13 with
rendered text. No checked markup provided the corresponding native ID or
full timestamp. Eight of the 13 clock labels matched multiple index records.

The **Scroll up in the open Messenger.com chat** action moves only the
selected thread's message list. It never opens another conversation. Older
rows appeared while newer rows left the page. A separate comparison on the
Mac combined the before and after Accessibility snapshots with the local
ZIP. All 20 distinct text bodies matched after whitespace normalization,
including sender direction and displayed send minute. Four of five link
records had an exact URL token match. The fifth had only a partial URL
match. This is a single-thread feasibility test. The extension does not
assign text to native IDs or import it into Neon.

For the next test, use an already read conversation containing missing
records and measure whether loading older pages restores their IDs. Verify
identity independently before applying this to unattended collection.

## Secure storage export check

The signed-in Mac reached [Download your message storage data](https://www.facebook.com/secure_storage/dyi).
The page offered Last week, Last month, Last 3 months, Last 6 months,
Last year and From account creation. With Messages selected and Media
cleared, Download file requested the Facebook account password even after
Messenger PIN restoration. No unattended export has been verified.

### Live ZIP comparison on 31 December 2026

Last month with media disabled yielded five one-to-one chats, 59 distinct
message IDs, 59 sender names and 58 nonempty texts. ZIP integrity passed.
Meta's export_report.json agreed on both counts, reported no failed threads
or decode failures and listed one skipped admin message.

* Of 46 Neon rows, 43 matched on native ID and send time to the second.
  All 43 agreed on direction when the sender name was mapped from known
  outgoing rows. Display names alone cannot establish durable identity.
* All 37 nonempty reference bodies were accounted for. 35 matched exactly
  and the two link entries contained the stored text inside longer values.
  The three missing IDs all had empty reference bodies. Their cause remains
  unknown. The admin skip cannot be attributed to a particular ID.
* Of 16 additional records, 15 predated 22 December. One was an outgoing
  text on 22 December absent from the reference set. No rows were imported.

Use the archive for reconciliation. Password confirmation, export freshness,
stable account and thread mapping, and coverage of group chats remain open
for unattended collection. The comparison reads the ZIP in place.

`facebook_archive.py` compares a local ZIP without extracting it. The
expected schema comes from [Chat Archive's secure importer](https://github.com/Meowwy/chat-archive/blob/main/app/archive/ingest/secure.py).
Run `python facebook_archive.py path/to/archive.zip` with a JSON array
on stdin. Each reference row contains `message_id`, `sec` (Unix seconds),
`n` (body length) and `h` (hex SHA-256 of the UTF-8 body or null).
Keep the reference rows in memory. Output contains aggregate counts only.
A unique text and second match is comparison evidence, never a substitute
for a native ID. Tests use generated fixtures.

## Message content check on 31 December 2026

**Full text is visible in an open, restored conversation. Reliable unattended
message capture is still unproven.** A read-only comparison found three inbox
previews that contained an entire known message. One preview matched an
outgoing message and showed Seen. Opening that conversation revealed four
complete known bodies including three older messages. Three sender labels
agreed with the stored direction and hour and minute. The comparison used
SHA-256 of candidate text against stored bodies. No individual sender ID or
recipient ID was verified.

In the same chat, the Chrome diagnostic found five English message labels,
three outgoing and two incoming. Three bodies were also present in the
rendered text. None of the five labels had both a native ID and a full
timestamp in the checked attributes. A read-only cursor in the message
store found 556 IDs. None of the three rendered bodies matched a top-level
`text` or `body` field there. No matching IDs appeared in the checked markup
for those three rows. One of the three clock minutes had multiple candidates.
Across the snapshot 103 distinct absolute minutes held multiple records.
Do not join by minute or use message text as a unique ID.

The seven missing IDs included four zero-length bodies and three nonempty
outgoing texts. Opening the sampled conversation did not change the 39 of
46 match count. No unread thread was selected. The check started and ended
with zero Chrome windows and did not write to Neon.

To repeat the counts-only test, leave one Facebook tab showing an already
read conversation. In PQM Collector extension options select **Check Facebook
messages**. The action runs only on request, reads the visible labels and
the single matching message store, and returns aggregate counts to the
options page. An absent or ambiguous database is reported separately. The
scheduled inbox check never selects a thread.

Verify a phone-only send and locked delivery independently before enabling
the daily job.

## After Messenger restoration on 31 December 2026

The signed-in extension saw 14 distinct thread paths, 13 encrypted, with no
restore prompt. The normal Chrome message store contained 556 distinct
ID and time pairs. Of 46 known Facebook messages in Neon, 39 matched by
native message ID and Auckland send time to the second. Neon holds whole
seconds for those rows. Chrome retains milliseconds.

All seven stored messages from 30 December matched. Four from 24 December,
two from 25 December and one from 27 December were absent. One Chrome ID
from 22 December was absent from the Neon sample. This comparison establishes
partial coverage of IDs and times only. No rows were written.

## Windowless alarm test

On the unlocked Mac, two alarms were overdue with zero Chrome windows and
started when another Chrome window opened. With Chrome's background permission
the two-minute alarm started after 120.067 seconds without intervention.
The window count went from zero to one to zero. The extension saved 11
encrypted links before closing. The variation from 14 visible links on the
first check rules out using that list as a completeness measure. Repeat while
locked and after restart. This is a one-shot alarm for the spike.

## Before Messenger restoration

The installed extension opened the signed-in menu on the unlocked, idle Mac.
It detected a restore prompt and 11 distinct encrypted thread paths. An
independent Accessibility check found a PIN field and a Forgot PIN button.
None of the 12 link suffixes in that check matched the four stored chat IDs
directly. This leaves ID mapping unresolved. The list changes as it loads.
No conversation was selected and no messages were imported.

Chrome returned to the same original ChatGPT window after success and timeout.
The locked desktop check remains open.

## Decision on 30 December 2026

Keep live collection open. Test the inbox using the same Chrome extension
approach as ChatGPT on the Kitchen MacBook. The monitor needs history created on other devices
while no local conversation was open. A foreground listener alone misses downtime.
Facebook profile views and searches belong to separate browsing evidence.

## Evidence

* The configured Mac jobs omit Facebook. `facebook_feed.py` drains an existing
  queue and reports `NoLiveFeed`. The queue contained zero pending items.
  Activity for the day remains unknown from that check.
* Neon held 46 messages across four conversations on 22–30 December Auckland
  time. There were 29 received and 17 sent, with 41 bodies. The latest was
  at 14:16 on 30 December. [The read-only comparison](verify_facebook.sql)
  found all 46 once in reconstruction with matching times and once in planner
  events by full event ID on the correct day. This measures delivery of stored
  rows only.
* Chrome recorded a visit to the Facebook home page at 22:03 Auckland time.
  The desktop was locked when checked. Both Python and Swift Accessibility
  returned application objects for the two Chrome windows. The sign-in state,
  inbox, history restoration status and effect of opening Messenger are unknown.
* After that visit, a read-only scan of Default's www.facebook.com IndexedDB
  using dfindexeddb's LevelDB manifest reader excluded recovered records.
  Store metadata identified database 4, store 3 as `message` in this snapshot.
  The standard value decoder rejected the V8 version 16 header. A diagnostic
  checked the typed messageId string and timestampMs double fields directly.
  All 107 distinct pairs dated from 20 July through 7 August. Zero matched the
  December sample. This rules out relying on that snapshot for daily collection.
  It does not establish account identity, readable bodies or how the cache
  behaves after opening Messenger. Store numbers and byte offsets are unsuitable
  for a permanent reader.

## Routes to test

The normal operating state is logged in with the screen locked. On 31 December
at 07:01 the Mac was on AC with system sleep disabled and the same screen lock
active since 21:38 on 30 December. Neon recorded successful Strava and ChatGPT
extension deliveries during that lock. The Accessibility failure leaves the
cause of the window lookup problem unresolved. Test Messenger from Chrome
itself while locked, with no dependency on an unlocked desktop.

### Run the availability probe

Use Chrome's Extensions page in the normal Mac session. Choose Load unpacked
and select `~/.pqm-activity/collector/pqm_chrome`. The PQM Collector extension
runs on installation, again after a two-minute alarm and on toolbar click.
Lock the desktop between checks. Open Extension options to compare desktop
state at the start and finish with visible thread-link counts. The badge
shows a count or an exclamation mark for a prompt or inconclusive check. Results stay
in local extension storage. The probe has no Neon writer or hourly schedule.

The probe opens an unfocused popup at Facebook home, checks the Messenger
menu and removes its own tab. It never follows a thread link. A positive
count establishes link visibility only. The English control labels, rendered
link format and preservation of unread state still need live verification.
Run `node --test test_pqm_chrome.cjs` for simulated Chrome and page checks.

### Acceptance checks

1. Use the regular Chrome session to inspect the Messenger list without
   selecting unread conversations. Check account identity, latest thread times,
   unread counts, pagination and any restore prompt. Repeat with the screen
   locked. Stop if navigation automatically selects an unread conversation.
2. Compare a previously read conversation with known phone and desktop
   messages. Require stable message and conversation IDs, author, direction,
   actual send time, body or attachment type and group participants. Determine
   whether history can be read without changing read receipts. List previews
   alone lose intermediate messages and task evidence.
3. Compare with personal exports. [Chat Archive](https://github.com/Meowwy/chat-archive)
   handles classic and encrypted exports separately. [Chatalysis users](https://github.com/stepva/chatalysis/issues/104)
   report missing recent chats from Accounts Center alone. No local export
   was available for comparison. Measure availability, native IDs and whether
   a fresh export can finish unattended before relying on it for daily use.
   [Meta's Page conversations endpoint](https://developers.facebook.com/docs/graph-api/reference/page/conversations/)
   targets Page inboxes.
4. Test an offline interval, delayed arrival across Auckland midnight, a
   restart, a quiet day and two overlapping reads. Reconcile every known ID
   in both day inputs before the 06:00 planner. Preserve unread state.
   Distinguish sign-in required, history unavailable, partial pagination and
   a complete scan with zero activity. Keep the job disabled until verified.
