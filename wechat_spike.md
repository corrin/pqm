# Personal WeChat on the Office MacBook

## Reader design, 2 January 2027

`wechat_reader.py` decides what to read. `wechat_screen.py` drives the window.

* **Changed chats.** Each `session_list` row's `AXTitle` holds the chat name, latest message and its time. A changed row means a changed chat.
* **Text.** Each `chat_bubble_item_view` in `chat_message_list` holds one whole message in `AXTitle`. Rows out of view are empty placeholders, and older rows load at the top while scrolling.
* **Time.** Rows without an identifier are time labels such as `19:41`, `Tuesday 19:03` or `2026-12-24 18:29`. A message gets the time of the label above it, so it can be a few minutes early. Milliseconds keep the order.
* **Sender and direction.** The sender's picture is 36 points in from the row's edge and 28 below its top. Yours is on the right and everyone else's on the left. Clicking it opens a card whose `head_view_` button holds the display name. Checked on 17 messages in seven chats.
* **Never double-click a picture.** WeChat sends that person a "pat".
* **Closing.** Clicking the open chat's row closes it. The reader closes each chat, because WeChat marks messages in an open chat as read when they arrive.
* **Identity.** WeChat gives no message ID. The chat, time label, text and position among identical texts under that label make one.
* **Unread.** The chat's right-click menu offers Mark as Read only while it is unread.
* **Limits.** Renaming a chat makes it look new. Display names are not verified contacts. Pictures and files appear only as WeChat describes them.

Below are earlier findings. Where they call the sender unreadable or the picture click unsuitable for a scheduled job, this section replaces them.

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

An
interactive test right-clicked the left avatar for each visible group
message and dismissed the menu without selecting its mention action.
Scrolling exposed the clipped avatar. Two passes gave the same four labels
in sequence, representing two distinct display names. Both cards offered
Add to Contacts and exposed neither a WeChat ID nor a phone number.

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
