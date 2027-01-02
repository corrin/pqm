#!/bin/bash
# Set up a collection Mac to run with nobody at it. Each step also works over SSH.
#   ./mac_unattended.sh prepare   screen lock off, nightly restart installed but inactive, then restart
#   ./mac_unattended.sh finish    after that restart: stop the login Keychain locking itself
# The nightly restart acts only while ~/.pqm-activity/restart-nightly exists.
set -euo pipefail
data=$HOME/.pqm-activity
keychain=$HOME/Library/Keychains/login.keychain-db
label=local.nightly-restart

case "${1:-}" in
prepare)
  rm -f "$data/restart-nightly"
  echo "Enter the Mac password to turn off the screen lock."
  sysadminctl -screenLock off -password -
  plist=$(mktemp)
  cat > "$plist" <<XML
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
<key>Label</key><string>$label</string>
<key>ProgramArguments</key><array><string>/bin/sh</string><string>-c</string>
<string>[ ! -f "$data/restart-nightly" ] || /sbin/shutdown -r now</string></array>
<key>StartCalendarInterval</key><dict><key>Hour</key><integer>0</integer><key>Minute</key><integer>0</integer></dict>
</dict></plist>
XML
  plutil -lint "$plist"
  echo "Enter it again to install the nightly restart."
  sudo install -o root -g wheel -m 644 "$plist" "/Library/LaunchDaemons/$label.plist"
  rm "$plist"
  sudo launchctl bootout "system/$label" 2>/dev/null || true
  sudo launchctl bootstrap system "/Library/LaunchDaemons/$label.plist"
  # PQM opens these itself, and Chrome only once the Keychain is open.
  for app in "Google Chrome" BlueBubbles; do
    osascript -e "tell application \"System Events\" to delete (every login item whose name is \"$app\")"
  done
  # Chrome must close while it can still save its sign-ins.
  launchctl bootout "gui/$(id -u)/local.pqm.collector" || true
  osascript -e 'quit app "Google Chrome"'
  for _ in {1..30}; do pgrep -xq "Google Chrome" || break; sleep 1; done
  if pgrep -xq "Google Chrome"; then echo "Chrome is still open. Nothing was restarted."; exit 1; fi
  echo "Restarting."
  sudo shutdown -r now
  ;;
finish)
  if ! grep -q "keychain open" <(grep " keychain " "$data/service.log" | tail -1); then
    echo "PQM reports the Keychain is still locked. Nothing was changed."; exit 1
  fi
  # A remote login has its own locked view of the Keychain. The desktop session has the open one.
  job=local.keychain-stay-open
  work=$(mktemp -d)
  out=$work/out
  # launchctl refuses a file without this extension.
  plist=$work/$job.plist
  plutil -create xml1 "$plist"
  plutil -insert Label -string "$job" "$plist"
  plutil -insert RunAtLoad -bool true "$plist"
  plutil -insert StandardErrorPath -string "$out" "$plist"
  plutil -insert ProgramArguments -json "[\"/bin/sh\",\"-c\",\"security set-keychain-settings '$keychain' && security show-keychain-info '$keychain'\"]" "$plist"
  launchctl bootstrap "gui/$(id -u)" "$plist"
  sleep 5
  launchctl bootout "gui/$(id -u)/$job" 2>/dev/null || true
  cat "$out"
  grep -q "no-timeout" "$out" && ! grep -q "lock-on-sleep" "$out"
  rm -r "$work"
  ;;
*)
  sed -n '2,5s/^# //p' "$0"; exit 2
  ;;
esac
