# Personal WeChat on the Office MacBook

## Reader design, 2 January 2027

PQM can build a live reader from these checks, which ran over SSH on the unlocked Mac:

* **Changed chats.** Each `session_list` row's `AXTitle` holds the chat name, latest message and its time. After scrolling the list to the top, a changed row means a changed chat. No chat needs opening to find out. A message from that evening had arrived by itself.
* **Text and time.** Each `chat_bubble_item_view` in `chat_message_list` holds one whole message in `AXTitle`. Rows without an identifier are time separators, so a message between two of them has only an approximate minute. The separate Chat History window gives the exact minute.
* **Sender.** Click 36 points in from the left edge and 28 points below the top of a message. The profile card's `head_view_` button holds the sender's display name. Escape closes the card. It named the sender of three out of three incoming messages. The same click on the right side opened nothing.
* **Direction, unproven.** An outgoing message should open the card from the right side instead. Test it with a message sent from the phone. `messages.sent_received` requires a direction, so store nothing until this passes.
* **Identity.** Use the chat, minute, text and its position among identical messages in that minute. WeChat gives no message ID.
* **Screen.** Apps hide their windows while the screen is locked. PQM keeps it unlocked.

Screen capture would also show direction, but PQM has no permission for it. The sections below are earlier findings. Where they call the sender unreadable or the picture click unsuitable for a scheduled job, this section replaces them.

## 31 December 2026, WeChat 4.2.1

**Decision** — Keep the scheduled check diagnostic. Do not infer an empty
day from an empty Mac pane or create message events from sidebar previews.
Neon held zero WeChat messages at the start of this test.

The ordinary Mac account had Accessibility permission. WeChat was closed.
Launching it reached the account screen. An Accessibility press returned
success while the screen stayed unchanged. Clicking Open WeChat on the
unlocked desktop resumed the saved account. The user dismissed a popup
during the test. The half-hourly job raises the window and clicks the button itself, which needs an unlocked screen.

The sidebar exposed ten populated controls and fifteen virtual placeholders
in the final sample. Nine context menus offered Mark as unread. I dismissed
each menu without selecting an action before opening the corresponding
chat. The tenth lacked that indication and stayed unopened. None of the
nine yielded message bubbles. The first pane also had zero rows and zero
visible children when queried directly. A separate Chat History window
for one chat said No content. This cannot establish what is on the phone.

## After the phone import

The user imported history. Six visible messages in a direct chat matched
the separate Chat History window in reverse order, including after reopening
it. The history rows appended a date and local minute to each text. Six
messages occupied four distinct minutes. The main pane had only two time
separators. Neither view supplied a unique message identifier or reliable
sender field. The accessible bubble frame spanned the full pane width.

Scrolling the conversation list to the top exposed recent chats hidden
behind virtual cells. Search matched three posts containing the group name.
Opening the already-read Torqos group's own Chat History instead matched
four visible message bodies including multiline text on 29 December, at
18:14, 18:15, 19:03 and 19:58. These are samples, not a count of the day.
No WeChat messages were uploaded. Never infer direction from a missing sender.

With one group and its Chat History window open, run
`python wechat_history.py` on the Mac to check the visible rows in memory.
It compares the newest-first history with the oldest-first pane and emits
counts and the latest minute. The command reads no sender names. An
interactive test right-clicked the left avatar for each visible group
message and dismissed the menu without selecting its mention action.
Scrolling exposed the clipped avatar. Two passes gave the same four labels
in sequence, representing two distinct display names. Both cards offered
Add to Contacts and exposed neither a WeChat ID nor a phone number.

The diagnostic accepts two in-memory sender samples for comparison.
Repeated minute, label and text combinations are counted, not collapsed.
These fields cannot establish a unique event ID or a contact binding.
Do not infer the sender from a nickname or assign outgoing direction
when the menu is missing. The avatar test requires an active unlocked
window. It is unsuitable for the scheduled job.

Preserve group evidence through ingestion. For busy hobby groups,
apply the morning review rule for busy groups. Include announcement activity
and supporting replies when participation is established. Avoid inferring
attention from the volume of messages received.

## Phone as source, Mac as receiver

Reopening the window returned to the signed-in session. My Account showed
that this device can log in without phone confirmation. Save chat history
and Automatically download content viewed on other devices were both enabled.
Neither My Account nor General exposed a control for ongoing reconciliation
of missed messages. No settings were changed.

Under More → Manage Chat History, **Import chat history to computer**
describes copying phone history and viewing the merged history on the Mac.
An individual chat also offered **Import chat history from phone**. The
bulk import dialog exposed no instructions through Accessibility.
Backup & Restore describes restoring to the phone.

[Desktop users](https://linux.do/t/topic/843615) report gaps even after
selecting sync at login and describe individual imports on the same network.
[Mac and iPhone users](https://www.reddit.com/r/Wechat/comments/1snqp09/)
also report missing older conversations. Test phone sends and receipts with
the Mac window closed, including a period offline. Using WeChat interactively
on the Mac must never be a prerequisite for daily collection.

## Available approaches

* [wechat-mcp](https://github.com/dustin573/wechat-mcp) reads Mac
  Accessibility text, scrolls with overlap and uses screen position for
  direction. It describes timestamps as separators. A sidebar preview
  can miss intervening messages. Text, row number and reusable UI identifiers
  cannot reliably distinguish repeated messages. Screen capture would
  require separate testing with the monitor locked.
* [WeChat backup and restore instructions](https://www.honor.com/global/support/content/en-us15833954/)
  describe restoring a computer backup to the phone. A backup alone
  supplies no readable daily records. [Phone-to-computer migration](https://support.ugnas.com/detail/article/en-US/545)
  is a separate operation. Verify availability on this account and Mac
  before relying on it for a historical import.

## Next experiment

1. Send a distinctive message from the phone to File Transfer while the Mac
   is signed in. Check arrival without opening any unread thread. Compare
   the phone timestamp with the actual message pane after verifying read state.
2. Compare two identical texts in a minute and one incoming direct message.
   Reopen and scroll to check identity, direction and individual send times.
   Require a reliable way to distinguish both copies after a restart.
3. Repeat while locked and across disconnection. Verify exactly one event per
   message in reconstruction and planner inputs before reporting success.

The half-hourly imports job records structural counts in
`~/.pqm-activity/wechat.json`. Check `collector.integration_status` for
the failure reason. No message bodies, names or screenshots are retained
by this probe.
