# Can PQM recover a day of Claude web activity?

Use an account export to measure what the morning review misses. For unattended
collection, first establish whether the relevant workspace has Enterprise
Compliance access. I found no documented personal equivalent that delivers
all saved messages by 06:00. Keep the Claude Web checklist item open.

## Why the receipt can be partial

`claude_web.py` submits the shared prompt in an ordinary chat and waits for a
Neon receipt. It validates delivery. It has no independent inventory of messages.
The zero-turn partial result for 28 December 2026 cannot establish inactivity.
[Anthropic's search guide](https://support.claude.com/en/articles/11817273-use-claude-s-chat-search-and-memory-to-build-on-previous-context)
describes relevance retrieval, separate Project scopes and a cross-search
capability for Duet. It gives no guarantee that ordinary chat can enumerate Duet.
Chrome visits help find omissions but miss other devices and include read-only visits.
[Incognito chats](https://support.claude.com/en/articles/12260368-use-incognito-chats)
do not appear in history. Treat deleted or unavailable messages as unrecoverable
unless independently evidenced.

## What other collectors do

| Method | What it can establish | Limitation for PQM |
|---|---|---|
| [Claude Explorer](https://github.com/davehaas/claudeExplorer) reads an [official export](https://support.claude.com/en/articles/9450526-export-your-claude-data) | A snapshot of retained account conversations, independent of which browser was open. Anthropic includes Duet chats, notes and scheduled tasks on Pro, Max and Ultra. | Settings → Privacy → Export data requires a request and emailed download. No delivery deadline. Check workspace permissions and Duet file layout. |
| [claude-auto-backup](https://github.com/Shy-Plus/claude-auto-backup) saves on a timer and chat changes | Evidence from the browser running the script. | A conversation used elsewhere may never open there. |
| [claude-sync](https://github.com/benthamite/claude-sync) uses a signed-in Chrome extension and local process. [claude-backup](https://github.com/twilligon/claude-backup) uses a standalone client. | Both enumerate organizations and fetch changed threads with branches. This catches replies to old conversations. [claude-takeout](https://github.com/bearspear/claude-takeout) also tracks IDs and update times locally. | Undocumented web interfaces, login expiry, [rate limits](https://github.com/yuting1214/claude-chat-export) and uncertain Duet coverage. [Consumer Terms](https://www.anthropic.com/legal/consumer-terms) restrict automated access unless permitted. Do not build on these interfaces without permission. Review the existing automated prompt under the same terms. |
| [Enterprise Compliance API](https://platform.claude.com/docs/en/manage-claude/compliance-content-data) | Documented updated-chat pagination and per-chat messages with sent times. | Requires authorized Enterprise access. Scope to the enrolled user and workspace. Verify Duet separately. [Analytics](https://platform.claude.com/docs/en/manage-claude/analytics-api) counts cannot provide task evidence. |

## Windows cache experiment

**Reject local cache as the sole daily source.** A read-only inspection of
Claude's IndexedDB in five Chrome profiles and Claude Desktop recovered
real conversation trees in one Chrome profile. Two successive samples had
17 chats and 122 distinct human turns. A later sample had 18 chats and 124
turns. All counted turns had text and timezone-aware creation times. The
later sample contained zero for 28 December 2026 in Auckland. It cannot
resolve the Mac review's zero for that day.

Four records showed explicit history limits. The stored message counts
were 33 of 231, 33 of 57, 36 of 67 and 56 of 195. In each case the
missing count matched `tree.historyWindow.floorIndex`. Even when
`messageCount` matches the messages on disk, the chat may be incomplete.
Chrome history contained 37 distinct chat IDs across the sampled profiles.
All 18 recovered IDs were among them. Visits span different dates and can
be read-only, so this ratio cannot measure message recall.

To repeat the diagnostic, inspect a disposable copy of the Claude origin's
IndexedDB LevelDB and its companion blobs. Check inline and external values,
including Snappy-compressed Blink records. Decode the V8 payload and select
`product=hub` records with a conversation tree. Compare `tree.messages`
length with `tree.treeSize`. Count human messages by conversation and
message UUID, checking `created_at` and text blocks. Exclude Code records.
Report aggregate counts only and discard the copy.

This exploratory scan used a bytewise iterator on a temporary copy, sampled
live files and read external blobs independently. It can miss records or
include stale versions. No matching Desktop trees surfaced with this decoder.
Neither result establishes what another device holds. An approved account
feed must also pass a test where a new reply in a long thread is sent on
another device and the collector never opens that thread locally.

## Reproduce the export check

Use Python 3.12 with Auckland zone data (`tzdata` on Windows). Keep the ZIP
under ignored `private/`. Run once per account snapshot.

```powershell
.\.venv\activity\Scripts\python.exe claude_export_probe.py private/claude.zip 2026-12-28
.\.venv\activity\Scripts\python.exe -m unittest test_claude_export_probe test_claude_web
```

Repeat `--expect CHAT_UUID` for conversations independently known to have
a sent turn. The probe reads only conversations.json, following the
[observed export schema](https://github.com/ArcticWinterSturm/Cantata/blob/main/docs/CLAUDE_STORAGE.md).
It counts distinct human message IDs within each chat on the Auckland date.
It reports malformed records and missing expected chats with a nonzero exit.
Zero exit only means those checks passed. It cannot classify automated prompts,
interpret branches, inspect separate Duet files or prove full coverage.
Synthetic tests cover duplicate records, a revisited thread, midnight, a 23-hour
day, invalid records and ambiguous ZIPs. No real account archive was available.

## Export mode

The [Thread-Save workflow](https://github.com/utkarshsharma2002us/Thread-Save/blob/main/daily_export.py)
informs the browser, mailbox and archive steps. PQM runs its own implementation
inside the existing Claude job. It uses your normal Chrome profile
without a debugging port. The [export feature](https://support.claude.com/en/articles/9450526-export-your-claude-data)
is documented. Browser automation requires permission under the applicable
[terms](https://www.anthropic.com/legal/consumer-terms). The live UI, mailbox,
manifest format, timing and workspace coverage need independent verification.

On 30 December 2026 the signed-in Windows web page opened the export
form directly. Custom was a radio control with six labelled date segments.
A 30-day request reached the email challenge. The Kitchen MacBook build
environment ran the controlled browser test using installed Chrome. The
database rollback trial checked a synthetic turn in reconstruction input.
These checks do not establish unattended retrieval.

1. Run `python pqm_collector.py` with the options below on Linux or macOS,
   using the user account that runs the collector. Paths below assume the default collector directory.
   Apply `claude_receipt.sql` after the collector, chat review and review context
   schemas. Run `test_claude_export.sql` in a test database.
2. Use your normal Chrome profile.
   Missing profile files stop collection. On macOS the job opens a temporary
   window in that profile and closes it after use. Run `--draft-check` to
   verify the signed-in composer without submitting a prompt. On Linux
   stage an existing account archive for import.
3. Run the collector with `--claude-gmail-setup your-address@gmail.com`
   in an interactive terminal. The hidden prompt takes a Gmail app password.
   Only a successful login and read-only search replace `claude-mail.json`
   in the collector data directory. This plaintext file is owner-only on
   Linux and macOS. It binds the password to the account and IMAP host.
   Test with `--claude-gmail-check your-address@gmail.com`.
   Expect `ClaudeGmailReady` before requesting a live export. This checks
   TLS, credential access, login, read-only INBOX selection and UID search
   without fetching messages or creating an export.
   The job opens INBOX read-only over verified TLS. Use a dedicated mailbox
   for export mail where possible. The credential itself may grant broader access.
4. Configure `~/.pqm-activity/claude-export.json` with owner-only permissions.
   Use the account UUID from a trusted export's conversation `account.uuid`
   and verify the sender and export verification subject in your mail.
   The domain setting below accepts only no-reply addresses at that exact
   domain, including the per-message suffix observed on the verification email.
   The values below are examples. Set `automation_permitted` to true only
   with permission for automated access. Omitting `export_code_subject`
   disables automated code entry. A challenge then stops the request.

```json
{
  "account_uuid": "replace-with-enrolled-account-uuid",
  "automation_permitted": false,
  "imap_host": "imap.gmail.com",
  "mailbox": "your-address@gmail.com",
  "sender": "mail.anthropic.com",
  "export_code_subject": "Your Claude confirmation code"
}
```

5. The presence of that file selects export mode, including when permission
   is false. For an offline-source trial, stage a **copy** of an existing
   ZIP as `~/.pqm-activity/claude-exports/YYYY-MM-DD.zip` before running
   `--claude-review YYYY-MM-DD`. This command writes to the configured Neon
   database. Use the probe above for a purely local check. Remove the config
   from the active path to select the ordinary prompt again.

The requested date range runs from the target day to the following day.
PQM checks native sent times in Pacific/Auckland and deduplicates on chat
and message ID across parts. It accepts direct Claude download or export
paths and JSON manifests with such links. Unknown hosts, missing account
IDs, unsupported formats and empty results cannot certify an idle day.
The collector excludes scheduled tasks identified by Claude's injected
context and PQM's own review prompts. An automation-only export reports
`ClaudeAutomationOnly` with zero personal turns and partial coverage.

Each user turn carries its native chat and message IDs and sent time.
When present, project_uuid supplies the provider's project ID. One direct
assistant child can add reply_id, reply_at and screened visible text in
reply_body. Tool payloads, reasoning, attachments and ambiguous branches
are excluded. The reply describes an outcome and cannot establish time
worked or completion on its own. Reconstruction attaches exact Chrome
visit IDs by provider and chat ID, plus the reviewed PQM purpose ref.

The private `claude-exports` directory holds the request marker, downloaded
ZIP or manifest, and numbered parts. A marker prevents duplicate requests.
Retries resume waiting for fresh mail or uploading staged data. A successful
receipt leaves a count and account marker and removes the staged downloads.
Failures can leave sensitive archives or temporary files. Keep this directory
private. If a request is interrupted before verification, inspect its status
before retiring its pending marker. Links may be single-use and expire after
24 hours. The scheduled job starts between 05:12 and 05:55 Auckland time.
Pending exports retry through the evening until Auckland midnight. Mail
polling on retries runs before opening a browser. For later arrivals use
the dated job.
Do not run overlapping exports from the same mailbox.

The scheduled job reports `ClaudePartial` even after a successful upload.
An existing partial review can gain timestamps and reply evidence when
the same chat and original wording match one-to-one. Its revision, order
and classifications stay intact. A mismatch reports `ClaudeReviewRetained`.
Check the scheduled delivery independently before relying on its coverage.

## Cross-device scope

Collect every human turn in the enrolled account across the phone, kitchen computer and other devices. A native app chat may have zero Chrome visits. Use the account conversation and message IDs and creation timestamp for evidence. Browser visits can add context but cannot gate inclusion. A successful export alone does not prove that every client, Project or workspace was represented.

## Live acceptance test

1. Compare the 28 December receipt with an export and a local list of known
   sends. Include an ordinary chat, a Project, Duet, a thread started earlier
   and updated again later, and a send from a second device. Use another day
   for any missing cases. Include a read-only visit as a negative control.
2. Compare each native ID, timestamp and user text locally. Investigate every
   mismatch, including edits, retries and truncated content. Separate scheduled
   runs and PQM prompts from human activity. Validate the Duet representation
   explicitly. Never infer human work from a scheduled task definition.
3. With an authorized feed, page changed chats through collection time with
   overlap from the last successful scan. Fetch all message pages and filter
   by message creation time between consecutive Auckland midnights. Persist
   progress only after durable delivery. Replay after interruption and verify
   one record per workspace, chat and message ID. Test expired access and a
   missing page. Both must leave coverage red.
4. Require all known sends and zero false sends or duplicates over a week
   before trusting morning delivery. Check the existing Neon review and planner
   by 06:00. Keep source coverage separate from Todoist matching. Use replies
   and later corrections to assess outcomes. A prompt alone proves no completion.
