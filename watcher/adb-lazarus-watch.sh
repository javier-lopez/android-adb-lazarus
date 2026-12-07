#!/usr/bin/env bash
# Watch the wireless adb link to an Android phone and bring it back without anyone typing an address or a port.
#
# The pairing (adbkey) is permanent, so the unknowns after a drop are the phone's address and the random TCP
# port of wireless debugging:
#   - the phone changes address when its wifi re-joins (it has one MAC per wifi network, and the router gives
#     each MAC its own lease), and Android switches wireless debugging off on that change;
#   - `adb tcpip 5555` opens a fixed port that outlives those changes (not a reboot) and moves the
#     wireless-debugging port to a new random one.
# So when the link is down this tries, cheapest first:
#   1. the last address on the last port that worked, then on the fixed port 5555;
#   2. every address of the LAN: lan.py knocks once on 5555 at each, which tells the hosts that are alive and
#      the ones with 5555 open, and reads the neighbour table to tell which carries a MAC of the phone;
#   3. on the hosts that may be the phone, a sweep of 30000-49999 for the wireless-debugging port.
# A host is the phone only when its serial number is the one recorded at the first link, so another device
# with adb open is never taken for it. After reconnecting on a random port this re-arms 5555 and moves to it.
#
# Pace: a round every 60 s. A host with a MAC of the phone is tried every round. A host nobody has identified
# is tried at most every 5 min, and every 15 min once the link has been down for an hour. A host known to be
# another device (it was alive while the phone was linked elsewhere) is never tried.
#
# Usage: adb-lazarus-watch.sh [ip ...]   each address adds its /24 to the search, beside the LAN's own
#        LAZARUS_DIR        folder of the state files (default ~/.cache/adb-lazarus)
#        LAZARUS_ADB        the adb command, arguments allowed (default "adb"; e.g. "docker exec my-adb adb")
#        LAZARUS_NO_FIXED=1 skips every attempt on 5555, to exercise the sweep path in a test
# State, in LAZARUS_DIR: address (last good "ip:port", for other tools to read), serial (the phone's serial
# number), phone-macs and other-macs (see lan.py). All of it is learned again at the next link, so it is a cache.
# It runs until killed and logs to stderr. Run one copy only, e.g. from cron under flock (see the README).
here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
dir=${LAZARUS_DIR:-${XDG_CACHE_HOME:-$HOME/.cache}/adb-lazarus}
mkdir -p "$dir"
state="$dir/address"
serial_file="$dir/serial"
extra=("$@")
# shellcheck disable=SC2086 # LAZARUS_ADB may hold a command with its arguments: it is split on purpose
adb() { timeout 12 ${LAZARUS_ADB:-adb} "$@"; }
net() { python3 -I "$here/lan.py" "$@"; }
# To stderr: connected() and others hand their value back on stdout, and a log line there becomes part of it.
log() { echo "$(date -u +%FT%TZ) $*" >&2; }

is_phone() { # is_phone <ip:port>: the device answers and its serial is the phone's
  local serial; serial=$(adb -s "$1" shell getprop ro.serialno 2>/dev/null | tr -d '\r\n')
  [ -n "$serial" ] || return 1
  [ -s "$serial_file" ] || { echo "$serial" > "$serial_file"; log "phone serial recorded from $1"; }
  [ "$serial" = "$(cat "$serial_file")" ]
}

connected() { # print the phone's "ip:port" when adb holds a live link to it; the last good one is asked first
  local live d
  live=$(adb devices | awk '$2=="device" && $1 ~ /^[0-9.]+:[0-9]+$/ {print $1}')
  for d in $(grep -sxF -f "$state" <<<"$live") $live; do
    is_phone "$d" && { echo "$d"; return 0; }
  done
  return 1
}

try() { # try <ip> <port>: connect and confirm it is the phone
  local out n
  for n in 1 2; do
    out=$(adb connect "$1:$2" 2>&1)
    if is_phone "$1:$2"; then echo "$1:$2" > "$state"; return 0; fi
    adb disconnect "$1:$2" >/dev/null 2>&1
    [[ $out == *"already connected"* ]] || break # a stale entry kept its dead socket: connect afresh, once
  done
  return 1
}

arm_fixed() { # arm_fixed <ip> <port>: open 5555 from a random-port link and move to it
  [ "$2" = 5555 ] && return 0
  adb -s "$1:$2" tcpip 5555 >/dev/null 2>&1
  local i; for i in 1 2 3 4 5; do
    timeout 3 bash -c "</dev/tcp/$1/5555" 2>/dev/null && break
    sleep 2
  done
  adb disconnect "$1:$2" >/dev/null 2>&1
  try "$1" 5555 && log "fixed port armed: $1:5555"
}

last_address() { # set last_ip and last_port from the state file; both empty unless it holds exactly "ip:port"
  last_ip="" last_port=""
  if [[ $(cat "$state" 2>/dev/null) =~ ^([0-9]{1,3}(\.[0-9]{1,3}){3}):([0-9]+)$ ]]; then
    last_ip=${BASH_REMATCH[1]} last_port=${BASH_REMATCH[3]}
  fi
}

reconnect() { # one round of the search; 0 when the link is back
  local last_ip last_port now gap wide=0 found ip st who ports p n
  last_address
  if [ -n "$last_port" ] && [ "$last_port" != 5555 ] && try "$last_ip" "$last_port"; then
    arm_fixed "$last_ip" "$last_port"; return 0
  fi
  [ -n "$last_ip" ] && [ -z "${LAZARUS_NO_FIXED:-}" ] && try "$last_ip" 5555 && return 0

  now=$(date +%s); gap=300; [ $((now - down_since)) -gt 3600 ] && gap=900
  [ $((now - last_wide)) -ge "$gap" ] && { wide=1; last_wide=$now; }
  found=$(net candidates "$dir" "$last_ip" "${extra[@]}")
  [ "$found" != "$last_found" ] && log "on the LAN: $(tr '\n' ',' <<<"${found:-nobody who could be the phone}")"
  last_found=$found
  while read -r ip st who <&3; do
    [ -n "$ip" ] || continue
    [ "$who" = unknown ] && [ "$wide" = 0 ] && continue
    [ "$st" = open ] && [ "$ip" != "$last_ip" ] && [ -z "${LAZARUS_NO_FIXED:-}" ] && try "$ip" 5555 && return 0
    ports=$(net sweep "$ip")
    log "sweep $ip ($who): $(tr '\n' ' ' <<<"${ports:-no open port}")"
    n=0
    for p in $ports; do
      n=$((n + 1)); [ "$n" -gt 8 ] && break
      if try "$ip" "$p"; then arm_fixed "$ip" "$p"; return 0; fi
    done
  done 3<<<"$found"
  return 1
}

[ "${BASH_SOURCE[0]}" = "$0" ] || return 0 # sourced by the tests: the functions only, no watch loop

down_since=0 last_wide=0 last_learn=0 last_found=""
while true; do
  if dev=$(connected); then
    [ "$down_since" != 0 ] && log "up again on $dev"
    echo "$dev" > "$state"; down_since=0; last_found=""
    now=$(date +%s)
    if [ $((now - last_learn)) -ge 1800 ]; then # who else is on the LAN while the phone is at this address
      last_learn=$now
      learned=$(net learn "$dir" "${dev%:*}" "${extra[@]}")
      [ -n "$learned" ] && log "learned: $learned"
    fi
  else
    [ "$down_since" = 0 ] && { down_since=$(date +%s); log "down"; }
    adb devices | awk '$2=="offline"{print $1}' | while read -r stale; do adb disconnect "$stale" >/dev/null 2>&1; done
    if reconnect; then log "reconnected on $(cat "$state")"; down_since=0; last_learn=0; fi
  fi
  sleep 60
done
