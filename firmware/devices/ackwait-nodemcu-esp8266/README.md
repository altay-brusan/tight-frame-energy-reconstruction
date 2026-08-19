# NodeMCU ESP8266 — Wi-Fi acknowledgement-wait energy

The paper's headline radio leg. One question: **when the application blocks
waiting for a reply that never arrives, does the radio stay powered?**

- *A-listen* — the radio holds receive through the wait, so waiting is
  expensive and never waiting is worth something.
- *A-doze* — the radio sleeps between beacons, so waiting is nearly free.

Published estimates for a 500 ms wait on this part differ by **5×**. The five
arms below settle it, and the answer turns out to depend entirely on one stack
parameter.

---

## 1. Build

```
cp src/wifi_credentials.h.example src/wifi_credentials.h   # then edit it
pio run -t upload -t monitor
```

Credentials go in `src/wifi_credentials.h`, which is git-ignored. Do **not**
edit `main.cpp` — it is generated, and it will be overwritten. A header is used
rather than `-D` build flags because SSIDs commonly contain spaces, which
survive a header verbatim but need fragile quoting as a command-line macro.

**The AP must be 2.4 GHz.** This chip has no 5 GHz radio, and a 5 GHz AP is
indistinguishable, from the node's side, from a switched-off AP or a wrong
passphrase — the node just reports `WL_NO_SSID_AVAIL`. That cost most of an
afternoon on 17 Aug. Check from the host first:

```
netsh wlan show networks mode=bssid
```

An Android hotspot forces itself onto the same channel as its own upstream Wi-Fi
connection, so a phone joined to a 5 GHz network brings its hotspot up on 5 GHz
and this board cannot see it. A Windows Mobile Hotspot with the band forced to
2.4 GHz was used for the shipped result.

Watch the monitor until it reports association, then **close it** — USB serial
traffic adds current to every reading that follows.

---

## 2. Wiring

Powered at **5.00 V into Vin** from a bench supply, **1 Ω** shunt in the supply
line. Use 1 Ω here, not the 99.2 Ω used on the WB55 encoder: this node draws
20–78 mA, where 99.2 Ω would drop several volts and the board would not run.

```
PSU 5V ──[ 1 Ω ]── Vin (NodeMCU)
           │   │
         CH1+ CH1-      DC coupled, 50 mV/div
                        (300 mV TX spikes must not clip)
```

Marker: **GPIO5 (D1)** → CH2.

These are **node-level** figures at 5 V: the regulator, the CP2102 bridge and
the power LED are included. That is the right boundary for a
joules-per-signal-at-the-node metric, but it must be stated — a bare ESP8266
module in modem sleep draws 1–2 mA, so most of the ~20 mA floor is *board*, not
radio.

---

## 3. The five arms

| Pulses | Arm | |
|---|---|---|
| 1 | radio off | floor |
| 2 | associated, idle, power save **on** | baseline |
| 3 | associated, idle, power save **off** | baseline |
| 4 | send + 500 ms wait, power save **on** | **key** |
| 5 | send + 500 ms wait, power save **off** | **key** |

The comparisons that matter are **4-vs-2** and **5-vs-3**: does *waiting* cost
more than merely being associated and idle? Each wait arm must be read against
the idle baseline **taken in the same power-save mode**, never against the other
one.

Two implementation points that are not cosmetic:

- **Where the packet goes.** The gateway, port 9999, by default. An unoccupied
  "blackhole" address never ARP-resolves, so lwIP quietly queues the datagram
  and nothing is transmitted, while ARP retries add spikes inside the plateau.
  The gateway always resolves, so the publish really leaves the radio; its ICMP
  port-unreachable reply is ignored by an unconnected UDP socket and does not
  end the wait.
- **How the wait is implemented.** `WiFiUDP` send, then `delay(500)`. This core
  has no BSD socket layer (`LWIP_SOCKET=0`, no RTOS task to block), so
  `recvfrom()` does not exist here; `delay()` yields to the Wi-Fi task and
  permits modem sleep, which is this platform's honest equivalent of a blocking
  wait. **Never** busy-poll `parsePacket()` — that keeps the CPU hot and makes
  every arm look like A-listen.

The plateau includes one short TX burst per 500 ms wait, about eight per window.
That mirrors a real publish-and-wait cycle and is part of the cost.

---

## 4. Sanity targets, not values to reproduce

From `../../../results/ackwait-energy/devices/esp8266/results/arms_2026-08-17.txt`, at
5.00 V. Taken in fixed-arm mode — see `../README.md`.

| Arm | mA | mJ over 500 ms | increment over its own idle |
|---|---|---|---|
| 1 radio off | 20 | 50 | — |
| 2 idle, PS on | 25.25 | 63 | — |
| 3 idle, PS off | 74.00 | 185 | — |
| 4 wait, PS on | 40.84 | 102 | **39 mJ** |
| 5 wait, PS off | 75.26 | 188 | **3 mJ** (within run-to-run variation) |

**The result:** the cost of waiting is not the wait, it is the doze opportunity
the wait destroys. With power save on, waiting multiplies current by 1.62 and
costs 39 mJ above idle. With power save off, waiting costs nothing measurable —
the radio was already at full receive. And note that waiting *with* power save
costs less than idling *without* it, 102 mJ against 185.

Arm 4 is the awkward one. Its current **oscillates** (roughly 26–70 mA) because
the radio wakes on the AP's DTIM schedule, so its mean is the quantity of
interest. Give it a long window and a slow average, or capture it on the scope —
a scope trace also yields the DTIM interval from the wake spacing, which should
be reported with any result, since it sets the doze schedule arm 4 is measuring.

**Record the power-save mode with every number.** A figure quoted under one
setting does not transfer to the other, and the setting moves the result further
than any choice of codec can.

---

## 5. What is not here

The `-D FIXED_ARM=n` mode, which holds one arm indefinitely so a
slowly-averaging PSU display converges on a real mean — it exists for arm 4
specifically, and it is what produced the published Table IV. It remains in
`../../shared/ackwait-energy/main.cpp`. See `../README.md`.
