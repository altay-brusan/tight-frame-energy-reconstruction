# ESP8266 NodeMCU — Experiment 2

The board the paper's ACK-wait figures refer to, and the only leg of Experiment 2
that has been measured.

**There is no firmware in this folder, and there must not be.** The firmware is
`../../../../firmware/shared/ackwait-energy/main.cpp`, one source built for both WiFi targets. This folder
holds what is specific to this board: the build command, the wiring, the power
arrangement, what to record, and the numbers obtained. The reasoning behind the
single-source rule is in `../../../encoder-energy/devices/wb55-cortex-m4f/README.md`
§5 — briefly, two builds drifting apart in source already voided one round of
published results in this project, so "one source, many targets" is treated as a
correctness property.

---

## 1. Build

From `code/firmware/shared/ackwait-energy/` (the directory holding `platformio.ini`):

```
pio run -e esp8266 -t upload -t monitor
```

`pio` is PlatformIO Core 6.1.19 at
`%USERPROFILE%\.platformio\penv\Scripts\pio.exe`. Platform `espressif8266`,
board `nodemcuv2` — change the `board` line if yours is a `d1_mini` or
`esp01_1m`. This is the default env, so a bare `pio run` builds it.

Before flashing, set `SSID` and `PASS` at the top of `../../../../firmware/shared/ackwait-energy/main.cpp`.
They are redacted in the published artifact.

### What is different about this chip, and why it is not a defect

The ESP8266 Arduino core has **no BSD socket layer** — lwIP is built with
`LWIP_SOCKET=0` and there is no RTOS task to suspend — so `recvfrom()` does not
exist here. The 500 ms wait is therefore implemented as `WiFiUDP` send followed
by `delay(500)`. On this chip `delay()` yields to the WiFi/system task, which is
exactly the condition under which modem sleep is permitted to engage, so it is
the platform's honest equivalent of a blocking receive. The ESP32 leg uses a
real blocking `recvfrom()` with `SO_RCVTIMEO`. State this difference in the
paper's methods; it is forced by the platform, not chosen.

**What must never be used:** a `parsePacket()` busy poll. An earlier revision did
that. A busy poll keeps the CPU hot for the whole wait, so every arm draws near
full current and every arm looks like A-listen — a confident confirmation of our
own hypothesis manufactured out of a measurement artefact.

---

## 2. Wiring

### Power and the shunt

Powered at **5.00 V into Vin** from a bench power supply, with the **1 Ω** shunt
in the supply line. Use 1 Ω here, not the 99.2 Ω used on the WB55 in Experiment 1:
this node draws **26–78 mA**, where 99.2 Ω would drop several volts and the board
would not run at all. Match the shunt to the plane — 99.2 Ω for a sub-milliamp
MCU rail, 1 Ω for a tens-of-milliamps node.

```
PSU 5V ──[ 1 Ω ]── Vin (NodeMCU)
           │   │
         CH1+ CH1-        DC coupled, 50 mV/div
                          (300 mV TX spikes must not clip)
```

Readings for the shipped result came from the PSU's own slow-averaging current
display, cross-checked by a Fluke 179 across the shunt in DC mV and by scope
captures showing the same envelope. Note that these are **node-level** figures at
5 V, so the regulator and board overhead are included — which is the right
boundary for the paper's joules-per-signal-at-the-node metric, but must be said.

### Marker GPIO

**GPIO 5 = D1** on the NodeMCU. (The ESP32 leg uses GPIO 4; the firmware picks
the pin from the platform macro.) Scope CH2, 1 V/div, trigger rising. The pin
pulses N times to announce arm N, then holds HIGH for the plateau.

### Serial

Over the board's USB at 115200. Read it to confirm association, the assigned IP,
the resolved blackhole address and the RSSI — then **close the monitor**. USB
traffic adds current to the rail you are about to measure.

### The AP

A 2.4 GHz access point. The shipped measurement used a phone hotspot whose
SSID is not published. **The AP's DTIM interval is part of the result**, not a nuisance
parameter: it sets the doze schedule that arm 4 is measuring. Recover it by
zooming to 20 ms/div on arm 4 and measuring the beacon sawtooth period, and
report it with any re-measurement.

### The destination that never answers

No peer board is needed anywhere in this experiment — a working receiver would
end the wait and destroy the measurement. The firmware publishes to the
**gateway on port 9999**. The gateway is chosen deliberately: it always
ARP-resolves, so the packet genuinely leaves the radio, and an unconnected UDP
socket ignores any ICMP port-unreachable reply. Do **not** revert to the older
"unoccupied .254 address" trick: that address never ARP-resolves, so lwIP
quietly queues the datagram, nothing is transmitted, and ARP retries pollute the
plateau with spikes.

---

## 3. The five arms, and what to record

| Pulses | Arm |
|---|---|
| 1 | WiFi off (floor) |
| 2 | associated, idle, power-save ON |
| 3 | associated, idle, power-save OFF |
| 4 | **send + 500 ms wait, power-save ON** |
| 5 | **send + 500 ms wait, power-save OFF** |

**The comparisons that matter are 4-vs-2 and 5-vs-3**: does *waiting* cost more
than merely being associated and idle? Record the mean current in each of the
five plateaus, plus the arm-4 beacon sawtooth period (the DTIM interval), plus
the supply voltage and the measured shunt value.

Reading the verdict:

| Arm 4 looks like | Verdict |
|---|---|
| flat ~65–75 mA, close to arm 5 | **A-listen** — the radio does not sleep through the wait |
| ~15 mA baseline with ~70 mA spikes every ~100 ms | **A-doze** — waiting is cheap |
| arm 4 ≈ arm 2 | strongest form of A-doze |

### Sanity checks that catch a bad run

1. **Arm 1 must be genuinely low.** `WiFi.mode(WIFI_OFF)` alone leaves the RF
   powered on this chip — it measured 81 mA instead of the true floor. The
   firmware calls `WiFi.forceSleepBegin()`; if arm 1 is not clearly the lowest
   arm, that call is not taking effect and nothing else can be trusted.
2. **Arm 2 must decay.** Power-save-on idle starts near 78 mA and settles to
   ~28 mA as modem sleep engages. A flat arm 2 means the idle is being done in
   chunks too short for doze to engage — the firmware idles in 500 ms chunks for
   exactly this reason. A flat arm 2 that equals arm 3 is the signature of that
   bug and makes the whole PS-on comparison meaningless.
3. **Arms 2 and 3 must differ.** If they do not, power-save is not actually
   being switched and arms 4 and 5 measure the same thing twice.
4. **Serial monitor closed** during every reading, and the marker probe contact
   checked — a bad marker probe cost this experiment a session's captures.
5. **Confirm association before starting.** If WiFi failed, arms 2–5 are
   meaningless; the firmware says so on the serial port.

---

## 4. Results actually obtained

`results/arms_2026-08-17.txt` -- 17 Aug 2026, FIXED_ARM firmware (one arm per
binary, chosen at compile time), PC Mobile Hotspot forced to 2.4 GHz, 5.00 V
into Vin, 1 ohm shunt. Node-level current, so the NodeMCU's regulator, USB
bridge and LED are inside every figure; that overhead is constant across arms
and cancels in every arm-to-arm difference.

| Arm | State | Current @ 5 V | Read from |
|---|---|---|---|
| 1 | Wi-Fi off | 20 mA | PSU, the floor |
| 2 | associated idle, PS on | 25.25 mA mean (median 23.3, floor 21.3) | scope |
| 3 | associated idle, PS off | 74 mA, flat | PSU |
| 4 | send + 500 ms wait, PS on | 40.84 mA mean of two runs | scope |
| 5 | send + 500 ms wait, PS off | 75.26 mA mean of two runs | scope |

**The verdict: the cost of waiting is not the wait, it is the doze opportunity
the wait destroys.**

- **PS on.** 25.25 mA idling becomes 40.84 mA waiting: a ratio of 1.62, about
  +15.6 mA, about +39 mJ over one 500 ms window. Arm 4's median and floor sit
  exactly on arm 2's, so the radio really does doze for about half the record
  and the mean is pulled up by the listening periods and one TX burst per cycle.
  That is neither pre-registered regime -- not free, and not full listen either.
- **PS off.** 74.00 mA idling becomes 75.26 mA waiting, inside run-to-run
  variation. Waiting is free here because the radio never left continuous
  receive -- and so fire-and-forget saves nothing here either.

So the frame arm's advantage cannot come from the PS-off case. It comes from the
PS-on case, where a fire-and-forget sender drops to the 21 mA floor while an ARQ
sender pays 41 mA through every acknowledgement timeout.

### `results/scope/` -- the captured traces

Nine `.npz` records from `../../scope_capture.py` (Rigol MSO8104 over USBTMC),
1M points over 20 s each. Three are labelled failures and one is valid but was
taken across a different shunt; they are kept because they are trivially
distinguishable from the valid records, which is the acquisition gates working
rather than clutter. `arms_2026-08-17.txt` names the exact record behind every
number in the table above.

**Outstanding for this board:** the DTIM interval is still unmeasured. The
wake-interval detector reports 1.4-6.5 ms against a ~100 ms beacon period, so it
is latching onto intra-burst structure rather than onto wakes. Not load-bearing
for any claim in the paper.

---

## 5. Reproducing the measured run

**Firmware: `../../../../firmware/shared/ackwait-energy/main.cpp`, the only copy.** There is none in this
folder and there must not be; the ESP8266 and ESP32 legs are comparable only
because they are one source. What differs on this chip is `#if`-bracketed inside
that file: the wait is `WiFiUDP` send plus a yielding `delay(500)` (no Berkeley
socket layer in this build), power save is `WiFi.setSleepMode()`, the marker pin
is GPIO 5 (D1), and `WiFi.forceSleepBegin()` is needed in arm 1 because
`WIFI_OFF` alone leaves the RF powered.

**One arm per binary, selected at compile time.** Run from
`ackwait-energy/`, one line per arm, reading the plateau before flashing the
next:

| Arm | State | Build and flash |
|---|---|---|
| 1 | Wi-Fi off (floor) | `PLATFORMIO_BUILD_FLAGS="-D FIXED_ARM=1" pio run -e esp8266 -t upload` |
| 2 | associated idle, PS on | `PLATFORMIO_BUILD_FLAGS="-D FIXED_ARM=2" pio run -e esp8266 -t upload` |
| 3 | associated idle, PS off | `PLATFORMIO_BUILD_FLAGS="-D FIXED_ARM=3" pio run -e esp8266 -t upload` |
| 4 | send + 500 ms wait, PS on | `PLATFORMIO_BUILD_FLAGS="-D FIXED_ARM=4" pio run -e esp8266 -t upload` |
| 5 | send + 500 ms wait, PS off | `PLATFORMIO_BUILD_FLAGS="-D FIXED_ARM=5" pio run -e esp8266 -t upload` |

Add `--upload-port COMx` if more than one board is attached — mixing arms across
boards is exactly the failure this table exists to prevent. The 17 Aug run is in
`results/arms_2026-08-17.txt`, its captures in `results/scope/`.

`pio` is not on PATH on the author's machine; invoke it as
`~/.platformio/penv/Scripts/pio.exe`, or work in the PlatformIO IDE terminal.
