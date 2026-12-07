#!/usr/bin/env python3
"""Network side of the adb watcher (adb-lazarus-watch.sh): where on the LAN the phone may be.

A fixed list of addresses loses the phone the day the router gives it another one. This looks at
the whole /24 of the LAN instead, and keeps the search polite:

  - one TCP knock on the fixed adb port (5555) per address tells which hosts are alive ("refused")
    and which have that port open ("open"); an address nobody holds stays silent and is dropped;
  - the neighbour table (IP -> MAC) is read after the knocks, which are what fills it. Under WSL2
    the table and the default route are Windows' (ARP.EXE, ROUTE.EXE): in NAT mode Linux sees only
    its virtual gateway;
  - two files remember what the MACs are. `phone-macs` holds every MAC the phone has had (it
    has one per wifi network it joins). `other-macs` holds devices that were alive while the phone
    was linked somewhere else, so they cannot be the phone and are never tried again.

Commands:
  candidates DIR [LAST_IP [EXTRA_IP ...]]  print "ip open|refused phone|unknown", best first
  learn DIR PHONE_IP [EXTRA_IP ...]        record the phone's MAC and the other devices alive now
  sweep IP                                 print the open ports of the wireless-debugging range

EXTRA_IP adds the /24 of that address to the search, beside the LAN's own and LAST_IP's.
"""
import asyncio
import glob
import os
import re
import subprocess
import sys

FIXED_PORT = 5555
SWEEP_PORTS = range(30000, 50000)
PHONE_MACS = "phone-macs"
OTHER_MACS = "other-macs"
WINDOWS = "/mnt/c/Windows/System32/"

_IP = r"(\d{1,3}(?:\.\d{1,3}){3})"
_MAC = r"([0-9a-fA-F]{2}(?:[-:][0-9a-fA-F]{2}){5})"


def parse_neighbours(text):
    """IP -> MAC from `arp -a` (Windows) or `ip neigh` (Linux), without broadcast and multicast."""
    table = {}
    for line in text.splitlines():
        m = re.match(rf"\s*{_IP}\s+(?:dev\s+\S+\s+lladdr\s+)?{_MAC}\b", line)
        if not m:
            continue
        mac = m.group(2).lower().replace("-", ":")
        if int(mac[:2], 16) & 1:  # the group bit: broadcast and multicast addresses
            continue
        table[m.group(1)] = mac
    return table


def parse_route(text):
    """(gateway, this machine's LAN address) from `route print -4 0.0.0.0` or `ip route get`."""
    best = None
    for line in text.splitlines():
        # A VPN adds half-routes (mask 128.0.0.0, gateway "On-link"); only a full default counts.
        m = re.match(rf"\s*0\.0\.0\.0\s+0\.0\.0\.0\s+{_IP}\s+{_IP}\s+(\d+)\s*$", line)
        if m and (best is None or int(m.group(3)) < best[0]):
            best = (int(m.group(3)), m.group(1), m.group(2))
    if best:
        return best[1], best[2]
    m = re.search(rf"\bvia\s+{_IP}\b.*\bsrc\s+{_IP}\b", text)
    return (m.group(1), m.group(2)) if m else (None, None)


def addresses(values):
    """The values that are IPv4 addresses and nothing else, in order."""
    return [v for v in values if re.fullmatch(_IP, v) and all(int(part) <= 255 for part in v.split("."))]


def prefixes(ips):
    """The /24 prefix ("a.b.c") of each address, in order, once each."""
    seen = []
    for ip in ips:
        if ip and ip.rsplit(".", 1)[0] not in seen:
            seen.append(ip.rsplit(".", 1)[0])
    return seen


def _numeric(ip):
    return tuple(int(part) for part in ip.split("."))


def plan(probe, neigh, phone_macs, other_macs, skip, last_ip):
    """Hosts worth trying, as (ip, "open"|"refused", "phone"|"unknown"), best first.

    "phone": the host carries a MAC the phone has used, or sits at the phone's last address with
    no MAC known. "unknown": nobody has identified it yet. Left out: the addresses in `skip`
    (gateway, this machine) and every host whose MAC is filed under other devices, even with the
    adb port open: a television with adb on would show its pairing dialog at each attempt.
    """
    out = []
    for ip, state in probe.items():
        if ip in skip:
            continue
        mac = neigh.get(ip)
        if mac in phone_macs:
            who = "phone"
        elif mac in other_macs:
            continue
        elif mac is None and ip == last_ip:
            who = "phone"
        else:
            who = "unknown"
        out.append((ip, state, who))
    out.sort(key=lambda c: (c[2] != "phone", c[1] != "open", _numeric(c[0])))
    return out


def learn(phone_ip, probe, neigh, phone_macs, other_macs):
    """New (phone MACs, other devices' MACs), given that the phone is linked at `phone_ip` now.

    Only a host that answered this probe is filed as another device: a table row that did not
    answer may be stale, and a stale row can be the phone's own previous address under a MAC not
    recorded yet. A MAC of the phone always wins over the other file.
    """
    phone, others = set(phone_macs), set(other_macs)
    if neigh.get(phone_ip):
        phone.add(neigh[phone_ip])
    for ip in probe:
        if ip != phone_ip and neigh.get(ip):
            others.add(neigh[ip])
    return phone, others - phone


def _run(cmd):
    """Output of a command, or "" when it cannot run.

    A Windows program started from cron has no WSL_INTEROP in its environment and may not find
    the interop socket by itself, so a failed run is repeated through each socket there is.
    """
    envs = [None]
    if cmd[0].upper().endswith(".EXE"):
        sockets = sorted(glob.glob("/run/WSL/*_interop"), key=os.path.getmtime, reverse=True)
        envs += [dict(os.environ, WSL_INTEROP=s) for s in sockets[:6]]
    for env in envs:
        try:
            done = subprocess.run(cmd, capture_output=True, timeout=8, env=env)
        except (OSError, subprocess.TimeoutExpired):
            continue
        if done.returncode == 0 and done.stdout:
            return done.stdout.decode("utf-8", "replace")
    return ""


def _on_wsl():
    return os.path.exists(WINDOWS + "ARP.EXE")


def neighbours():
    text = _run([WINDOWS + "ARP.EXE", "-a"]) if _on_wsl() else _run(["ip", "-4", "neigh"])
    return parse_neighbours(text)


def route():
    if _on_wsl():
        return parse_route(_run([WINDOWS + "ROUTE.EXE", "print", "-4", "0.0.0.0"]))
    return parse_route(_run(["ip", "-4", "route", "get", "1.1.1.1"]))


async def _knock(host, port, timeout, tries=2):
    for _ in range(tries):
        try:
            _, writer = await asyncio.wait_for(asyncio.open_connection(host, port), timeout)
            writer.close()
            return "open"
        except ConnectionRefusedError:
            return "refused"
        except (asyncio.TimeoutError, OSError):
            pass  # no answer: try once more, then report the address as silent
    return "silent"


async def _probe(nets):
    gate = asyncio.Semaphore(256)

    async def one(ip):
        async with gate:
            return ip, await _knock(ip, FIXED_PORT, 1.5)

    ips = [f"{net}.{n}" for net in nets for n in range(1, 255)]
    return {ip: state for ip, state in await asyncio.gather(*map(one, ips)) if state != "silent"}


async def _sweep(host):
    gate = asyncio.Semaphore(300)

    async def one(port):
        async with gate:
            return port, await _knock(host, port, 1.2)

    return sorted(p for p, state in await asyncio.gather(*map(one, SWEEP_PORTS)) if state == "open")


def _read(path):
    try:
        with open(path) as f:
            return {line.split()[0] for line in f if line.strip()}
    except FileNotFoundError:
        return set()


def _write(path, macs):
    with open(path + ".tmp", "w") as f:
        f.write("".join(mac + "\n" for mac in sorted(macs)))
    os.replace(path + ".tmp", path)


def _picture(last_ip, extra):
    """(probe, neighbours, addresses never to try) for the LAN and the networks asked for."""
    gateway, own = route()
    probe = asyncio.run(_probe(prefixes([own, last_ip, *extra])))
    neigh = neighbours()  # after the probe: the knocks are what fills the table
    if not neigh:
        print("lan.py: no neighbour table, so no host can be told apart by its MAC", file=sys.stderr)
    return probe, neigh, {gateway, own} - {None}


def main(argv):
    if len(argv) >= 2 and argv[0] == "candidates":
        folder, last_ip, extra = argv[1], (addresses(argv[2:3]) or [None])[0], addresses(argv[3:])
        probe, neigh, skip = _picture(last_ip, extra)
        phone_macs = _read(os.path.join(folder, PHONE_MACS))
        other_macs = _read(os.path.join(folder, OTHER_MACS))
        for candidate in plan(probe, neigh, phone_macs, other_macs, skip, last_ip):
            print(*candidate)
    elif len(argv) >= 3 and argv[0] == "learn":
        folder, phone_ip, extra = argv[1], argv[2], addresses(argv[3:])
        if not addresses([phone_ip]):
            # Learning from a wrong address would file the phone's own MAC under the other devices.
            sys.exit(f"lan.py: learn needs the phone's address, got {phone_ip!r}")
        probe, neigh, _ = _picture(phone_ip, extra)
        files = os.path.join(folder, PHONE_MACS), os.path.join(folder, OTHER_MACS)
        before = _read(files[0]), _read(files[1])
        after = learn(phone_ip, probe, neigh, *before)
        for path, old, new in zip(files, before, after):
            if new != old:
                _write(path, new)
        gained = len(after[0] - before[0]), len(after[1] - before[1])
        if any(gained):
            print(f"{gained[0]} new MAC of the phone, {gained[1]} new other devices")
    elif len(argv) == 2 and argv[0] == "sweep":
        for port in asyncio.run(_sweep(argv[1])):
            print(port)
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main(sys.argv[1:])
