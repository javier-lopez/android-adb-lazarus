#!/usr/bin/env bash
# Tests for the functions of adb-lazarus-watch.sh, with adb replaced by a stub (no phone, no network).
# Run: bash watcher/test_watch.sh
here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
LAZARUS_DIR=$(mktemp -d); export LAZARUS_DIR; trap 'rm -rf "${LAZARUS_DIR:?}"' EXIT
# shellcheck source=adb-lazarus-watch.sh
source "$here/adb-lazarus-watch.sh" # defines the functions; the watch loop runs only when the script is executed
fails=0
check() { # check <name> <got> <wanted>
  if [ "$2" = "$3" ]; then echo "ok   $1"; else echo "FAIL $1: got «$2», wanted «$3»"; fails=$((fails + 1)); fi
}
phone_linked() { # stub adb: one linked device at <ip:port> that answers with <serial>
  eval "adb() { case \"\$*\" in
    devices) printf 'List of devices attached\n$1\tdevice\n\n' ;;
    *'getprop ro.serialno') echo '$2' ;;
  esac; }"
}

# The first link records the serial and logs it. That log line once leaked into the value of connected(),
# and the watcher then filed the phone's own MAC under the other devices (2026-12-07).
phone_linked 192.168.1.23:5555 SERIAL123
check "connected prints only the address at the first link" "$(connected 2>/dev/null)" "192.168.1.23:5555"
check "the first link records the serial" "$(cat "$LAZARUS_DIR/serial")" "SERIAL123"
check "connected prints the address on later rounds" "$(connected 2>/dev/null)" "192.168.1.23:5555"

phone_linked 192.168.1.40:5555 ANOTHER
check "a device with another serial is not the phone" "$(connected 2>/dev/null)" ""

printf '2026-12-07T00:35:01Z some log line\n192.168.1.8:5555\n' > "$LAZARUS_DIR/address"
last_address; check "a damaged state file gives no last address" "$last_ip:$last_port" ":"
echo "192.168.1.8:39415" > "$LAZARUS_DIR/address"
last_address; check "a good state file gives the last address" "$last_ip:$last_port" "192.168.1.8:39415"

# With no LAZARUS_DIR the state lives in the user's cache folder: all of it is learned again at the next link.
home="$LAZARUS_DIR/home"
check "the state folder defaults to ~/.cache" \
  "$(unset LAZARUS_DIR XDG_CACHE_HOME; HOME=$home; source "$here/adb-lazarus-watch.sh"; echo "$dir")" \
  "$home/.cache/adb-lazarus"
check "the state folder follows XDG_CACHE_HOME" \
  "$(unset LAZARUS_DIR; XDG_CACHE_HOME=$home/xdg; source "$here/adb-lazarus-watch.sh"; echo "$dir")" \
  "$home/xdg/adb-lazarus"

exit $((fails > 0))
