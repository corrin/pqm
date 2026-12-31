# Personal WeChat on the Kitchen MacBook

## 31 December 2026, WeChat 4.2.1

**Decision** — Keep the scheduled check diagnostic. Do not infer an empty
day from an empty Mac pane or create message events from sidebar previews.
Neon held zero WeChat messages at the start of this test.

The ordinary Mac account had Accessibility permission. WeChat was closed.
Launching it reached the account screen. An Accessibility press returned
success while the screen stayed unchanged. Clicking Open WeChat on the
unlocked desktop resumed the saved account. The user dismissed a popup
during the test. Unattended startup and locked operation remain unverified.

The sidebar exposed ten populated controls and fifteen virtual placeholders
in the final sample. Nine context menus offered Mark as unread. I dismissed
each menu without selecting an action before opening the corresponding
chat. The tenth lacked that indication and stayed unopened. None of the
nine yielded message bubbles. The first pane also had zero rows and zero
visible children when queried directly. A separate Chat History window
for one chat said No content. This cannot establish what is on the phone.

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
