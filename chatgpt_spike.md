# ChatGPT history spike

## Account sync acceptance

The [deployed collector](collector_setup.md#chatgpt-account-sync) runs separately from these read-only probes. On 30 December 2026 the live preview identified 87 relevant conversations among 422 listed entries. The first upload yielded 416 distinct timed user turns in 68 conversations since the 15 December cutoff. Two turns carried Project IDs, 390 had visible replies and 197 had no same-day Chrome visit. Both reconstruction and planner contained every timed ID once. The repeat run selected 12 chats and replayed 67 turns with unchanged totals.

On 29 December both prior excerpts gained native timestamps. The account feed supplied 36 timed turns that day, including 35 replies. Across the reporting period, 48 legacy entries remained untimed. Keep coverage partial until reconciled. Absence of a Chrome visit cannot identify which client sent a message.

## Initial probe decision

Keep the current review partial. Browser text alone cannot date work reliably. Use native message times and IDs from a verified structured source. Keep the account inventory independent of browser visits so that app-only chats can enter the timeline. Compare a real account export with the existing review before changing ingestion. Keep automated jobs out of the human timeline. No new scheduled job or Neon writes are part of this spike.

## Live observations, 30 December 2026, Pacific/Auckland

The Mac used ordinary signed-in Chrome and closed its task windows. The first sidebar sample exposed 16 conversation links, including six Project routes. On 29 December, ten synced visits referenced two chats. Opening them showed three user turns and three replies each across their visible histories. Each of the two stored excerpts matched a visible text block using whitespace-normalised hashes. Neither stored excerpt had a send time or chat ID. No individual send times were exposed in the tested text and controls. The duration labels described response generation. The six visible turns cannot all be assigned to 29 December.

The 28 December sample included two visited chats, one missing from the sidebar. Opening the missing chat by ID exposed two user turns and two replies. A separate Project conversation from the sidebar yielded three of each. Two reads agreed within each tested page. This verifies visible text stability only. The accessible view may omit earlier messages, edited branches, attachments and unloaded chats. Phone-only and archived coverage remain unverified. A Project route alone does not establish when the user worked on it.

## Existing implementations

* [Dev With Coffee](https://devwithcoffee.com/blog/parse-chatgpt-conversations-json-javascript) describes following parents from the selected node. The author tested synthetic examples. Use this for visible context and evaluate off-branch human work separately.
* [abacaj](https://github.com/abacaj/chatgpt-backup/blob/main/backup.js) preserves message times but flattens the mapping and omits IDs. [Snatcher](https://gist.github.com/jdefrancesco/7b0826a21b20b5ed8a58cd034a96bee9) enumerates Projects but writes export-time Markdown in reverse order and loses message times and IDs.
* [ChatGPT Local Sync](https://github.com/XReyRobert/chatgpt-conversations-sync-chrome-extension) uses incremental inventory and retains raw JSON. [ChatGPT Exporter](https://github.com/n89nanda/chatgpt-exporter) documents pinned, archived and Project support with manual start.
* [benthamite/chatgpt-sync](https://github.com/benthamite/chatgpt-sync/blob/main/extension/background.js) is the closest architectural reference. Its worker enumerates active, archived and Project conversations, merges IDs, and revisits recent changes to handle lagging update times. Its listener, Git archive and browser extension were not installed or run.
* Unofficial web interfaces can change. [OpenAI's consumer terms](https://openai.com/policies/terms-of-use/) restrict automated extraction. Use a permitted account data source. [Official exports](https://help.openai.com/en/articles/7260999-exporting-your-chatgpt-history-and-data) can take seven days. They can support reconciliation without guaranteeing a daily deadline.

## Repeatable checks

Run `python -m unittest test_chatgpt_probe`. On the monitoring Mac, `python chatgpt_probe.py 2026-12-29` samples up to three synced conversations and one additional Project link through Accessibility. It compares visible text in memory and reports counts only. The date selects browser visits, never message dates.

Run `python chatgpt_export_probe.py PRIVATE_ARCHIVE 2026-12-29` on a private ZIP or conversation JSON file. This counts candidate user messages on the selected branch by Auckland date and checks for a following visible reply. Counts can include automation. This probe does not certify completeness, associate an account or publish evidence. No real account ZIP was available during the spike.

Before ingestion, compare native chat and message IDs, timestamps and reply links with known sends across a phone, desktop, Project, archive and reopened thread. Verify edited branches, cross-midnight replies, retries and a missing page. Retain the last good review on incomplete reads. Confirm per-turn evidence in reconstruction and planner events without duplicating prior reviews.
