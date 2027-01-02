#!/bin/bash
# Check that the collection Mac came back after a restart. Opens nothing.
#   ssh user@host 'bash -s' < check_mac.sh
bad=0
check() { if eval "$2" >/dev/null 2>&1; then echo "ok    $1"; else echo "FAIL  $1"; bad=1; fi; }
root="$HOME/.pqm-activity"
open() { pgrep -x -U "$(id -u)" "$1"; }

echo "Started $(date -r "$(sysctl -n kern.boottime | sed 's/^{ sec = \([0-9]*\).*/\1/')" '+%a %d %b %H:%M'), now $(date +%H:%M)"
check "user session on screen" '[ "$(stat -f %u /dev/console)" = "$(id -u)" ]'
check "no password prompt"     '! pgrep -x SecurityAgent'
check "internet"               'curl -sf --max-time 10 -o /dev/null https://www.apple.com'
check "wired network"          '! route -n get default | grep -q "interface: $(networksetup -listallhardwareports | grep -A1 Wi-Fi | sed -n "s/Device: //p")\$"'
check "PQM Collector"          'launchctl print "gui/$(id -u)/local.pqm.collector" | grep -q "state = running"'
check "Chrome"                 'open "Google Chrome"'
check "BlueBubbles answers"    'curl -sf --max-time 10 -o /dev/null http://localhost:1234/'
check "voice commands"         'nc -z -w 5 localhost 10300'
check "RustDesk"               'pgrep -i rustdesk'
check "Signal receives"        '[ "$(jq -r .signal.checked "$root/activity-state.json" | cut -c1-19)" \> "$(date -u -v-30M +%Y-%m-%dT%H:%M:%S)" ]'
locked=$(ioreg -n Root -d1 | grep -q '"CGSSessionScreenIsLocked"=Yes' && echo locked || echo unlocked)
echo "Screen $locked"
exit $bad
