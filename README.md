# android-adb-lazarus

Wireless adb that comes back by itself: after a reboot, after a wifi change, and when the phone
gets a new IP address.

## The problem

A phone you drive over wireless adb (automation, tests, a device on a shelf) keeps dropping off,
and each time someone has to pick it up:

- Android switches **wireless debugging off** at every reboot and whenever the wifi network
  changes. A reboot switches USB debugging off too on some phones, and with both off the adb
  daemon stops.
- The wireless-debugging **port is random** and changes each time it comes back.
- The phone's **address changes**: Android uses one MAC address per wifi network, the router
  gives each MAC its own lease, so moving between two networks of the same router is enough.

## How it works

Two halves. The phone switches debugging back on; the computer finds out where the phone is now.

```
 WHAT BREAKS THE LINK          ┌──────────────────── PHONE ─────────────────────┐
                               │                                                │
 reboot ─────────────────────► │ Android switches off: USB + wireless debugging │
 wifi re-joins ──────────────► │ Android switches off:       wireless debugging │
                               │                                                │
                               │  app "ADB Lazarus": four triggers, one job     │
                               │  ┌─────────────────────────────┐               │
                               │  │ 1 boot                      │─┐             │
                               │  │ 2 exact alarm, every 5 min  │─┤  writes:    │
                               │  │ 3 service: "wifi connected" │─┼► USB  = on  │
                               │  │ 4 system jobs (safety net)  │─┘  wifi = on  │
                               │  └─────────────────────────────┘       │       │
                               │                                        ▼       │
                               │        adb listens on a RANDOM port            │
                               └───────────────────────┬────────────────────────┘
                                                       │  the LAN
                               ┌───────────────────────┴────── COMPUTER ────────┐
                               │ adb-lazarus-watch.sh (one copy, e.g. from cron)│
                               │                                                │
                               │ link up? ── yes ──► nothing to do              │
                               │     │ no                                       │
                               │     ▼                                          │
                               │ 1 last address: last port, then port 5555      │
                               │ 2 one knock on 5555 at every address of the LAN│
                               │ 3 port sweep, only on hosts that may be the    │
                               │   phone (by MAC address)                       │
                               │     │ connected, and the serial number matches │
                               │     ▼                                          │
                               │ re-arms fixed port 5555, writes "ip:port" to   │
                               │ the state file ◄── your other tools read it    │
                               └────────────────────────────────────────────────┘
```

**The app** (`app/`, about 17 KB, no dependencies) writes two system settings, `adb_enabled` and
`adb_wifi_enabled`, back to 1 whenever it finds them off. It has four independent triggers
because vendor Android builds hold each of them back in their own way: a boot receiver, an exact
alarm every 5 minutes, a foreground service told by the system when wifi connects, and two
persisted jobs.

**The watcher** (`watcher/`) runs on the computer. When the link is down it looks for the phone,
cheapest attempt first:

1. The last address that worked, on its last port and on the fixed port 5555.
2. One TCP knock on port 5555 at each of the 254 addresses of the LAN (about 3 seconds). It tells
   which hosts are alive and which have 5555 open. `adb tcpip 5555` survives a wifi change, so
   this alone finds a phone that changed address without rebooting.
3. A sweep of ports 30000-49999, for the random wireless-debugging port, only on hosts that may
   be the phone. After connecting it runs `adb tcpip 5555` again and moves to that port.

How it tells the phone from everything else on the network:

| State file | Holds | Effect |
|---|---|---|
| `serial` | The phone's serial number, recorded at the first link | A host is the phone only if its serial matches |
| `phone-macs` | Every MAC address the phone has had | A host with one of these is tried every round (60 s) |
| `other-macs` | Devices that were alive while the phone was linked at another address | Never tried, even with port 5555 open |
| `address` | The last good `ip:port` | What your other tools read |

A host nobody has identified yet is tried at most every 5 minutes, and every 15 minutes once the
link has been down for an hour. So the port sweeps go to the phone, not to the television.

## Requirements

- **Phone:** Android 14 or newer, developer options on, wireless debugging paired once with the
  computer, and the wifi network accepted for wireless debugging once ("Always allow on this
  network").
- **Computer:** Linux or WSL2, on the same /24 network as the phone, with `bash`, `python3`,
  `timeout` and `adb` (or any command that runs it, such as `docker exec my-adb adb`).

## Setup

### 1. The app, on the phone

Build it with the SDK's own tools, no Gradle (the first build makes `app/signing.ks`; keep it, so
later builds install as updates):

```sh
cd app
docker run --rm -v "$PWD":/app -w /app ghcr.io/cirruslabs/android-sdk:35 sh build.sh
```

Install it and give it what it needs:

```sh
adb install build/adb-lazarus.apk
adb shell pm grant io.github.javier_lopez.adblazarus android.permission.WRITE_SECURE_SETTINGS
adb shell pm grant io.github.javier_lopez.adblazarus android.permission.POST_NOTIFICATIONS
adb shell dumpsys deviceidle whitelist +io.github.javier_lopez.adblazarus
```

Then, on the phone:

- **Open the app once.** Android delivers no boot broadcast to an app that was never opened. Its
  screen shows the last check and a short log.
- **Exempt it from the vendor's battery manager.** On Honor and Huawei: Settings → Apps → App
  launch → ADB Lazarus → manage manually, and allow auto-launch, secondary launch and run in
  background. Other vendors have their own screen for this.
- **Leave its notification alone.** It belongs to the foreground service. Force-stopping the app
  cancels its alarms until you open it again.

### 2. The watcher, on the computer

Connect to the phone once by hand (`adb connect <ip>:<port>`), then start the watcher. The first
device it links to is recorded as the phone. From cron, one copy at a time:

```cron
*/5 * * * * flock -n $HOME/.adb-lazarus.lock $HOME/android-adb-lazarus/watcher/adb-lazarus-watch.sh >> $HOME/.adb-lazarus.log 2>&1
```

It runs until killed; cron and `flock` only start it again if it ever dies.

| Variable | Default | Meaning |
|---|---|---|
| `LAZARUS_DIR` | `~/.cache/adb-lazarus` (under `$XDG_CACHE_HOME` when set) | Folder of the state files |
| `LAZARUS_ADB` | `adb` | The adb command, arguments allowed: `"docker exec my-adb adb"` |
| `LAZARUS_NO_FIXED` | unset | `1` skips every attempt on port 5555, to test the sweep path |

Addresses given as arguments add their /24 to the search, beside the computer's own network.

Your scripts then take the address from the state file:

```sh
adb -s "$(cat ~/.cache/adb-lazarus/address)" shell getprop ro.product.model
```

The state is a cache: delete the folder and the watcher learns it again at the next link, taking the first
device that answers adb as its phone. That is also how you make it watch a different phone.

## What you are switching on

This is for a development phone on a network you trust.

- `WRITE_SECURE_SETTINGS` lets an app change protected system settings. This app writes two of
  them and nothing else, but the permission itself is broad.
- Wireless debugging stays on, and port 5555 stays open to the LAN. adb still asks for a paired
  key, so the phone is as safe as the computers holding that key and the network they share.
- While the link is down the watcher sends one connection attempt per address of your LAN per
  minute, and port sweeps to the hosts described above.

## Measured

On one phone (Honor JDY-LX3, Android 16, MagicOS 10), with the watcher on WSL2 and adb in a
Docker container. The figures were taken with this code built under its earlier package name.

| Situation | Result |
|---|---|
| Wireless debugging switched off by hand | The app switched it back on after 4 min 42 s (the 5-minute alarm) |
| Reboot | The app wrote both switches 3 min 28 s after the reboot command, as soon as the phone was up |
| Phone at an address the watcher did not know, port 5555 open | Link back in 17 s |
| Same, and port 5555 unusable (the state after a reboot) | Recognised by its MAC, swept, link back in 11 s |

One end-to-end reboot was timed with an earlier watcher that swept at most every 5 minutes: the
link was back 8 min 59 s after the reboot command. The current watcher tries a known phone every
minute; that end-to-end figure has not been measured again.

## Limits

- The watcher searches the computer's own /24 and the /24 of the phone's last address. A phone on
  another network (another router, mobile data) cannot be reached.
- A wifi network that was never accepted for wireless debugging makes Android show its dialog
  once; someone has to tap it.
- Tested on MagicOS only. Other vendor builds may hold the triggers back differently and need
  their own battery exemptions.
- If the phone's MAC randomisation is set to change on every connection, the watcher cannot know
  it by MAC and falls back to the slower pace for unidentified hosts.
- Under WSL2 the neighbour table and the default route come from Windows (`ARP.EXE`,
  `ROUTE.EXE`). On plain Linux they come from `ip neigh` and `ip route`; that parsing is unit
  tested, but the path has not been run on a real network yet.

## Tests

```sh
python3 -I -m unittest discover -s watcher -p 'test_lan.py'   # the search logic: 22 tests
bash watcher/test_watch.sh                                    # the watcher's functions, adb stubbed: 8 checks
```

Neither needs a phone or a network.

## License

WTFPL, version 2: do what you want with it. See [LICENSE](LICENSE).
