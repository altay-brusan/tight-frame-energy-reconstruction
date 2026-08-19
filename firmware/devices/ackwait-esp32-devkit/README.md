# ESP32-D0WD-V3 devkit — Wi-Fi acknowledgement-wait energy

The second system-on-chip leg. It exists because the ESP8266 result could have
been an artefact of *that platform's* yielding delay rather than a property of
the radio, and this chip reaches the waiting state by a completely different
route.

| | how the 500 ms wait is implemented |
|---|---|
| ESP8266 | no BSD socket layer exists, so: `WiFiUDP` send, then `delay(500)`, which yields to the Wi-Fi task |
| **ESP32** | a real blocking `recvfrom()` with `SO_RCVTIMEO = 500 ms`; the FreeRTOS task genuinely suspends and the CPU leaves the bus |

If the ESP8266's cost of waiting were a yielding-delay artefact, this chip would
doze through a blocking socket wait and show ≈1×. It does not: it shows 1.48×,
against the ESP8266's 1.62×. Two unrelated routes to the same state, and the
wait is expensive on both.

---

## 1. Build

```
cp src/wifi_credentials.h.example src/wifi_credentials.h   # then edit it
pio run -t upload -t monitor
```

Credentials go in `src/wifi_credentials.h` (git-ignored). Do **not** edit
`main.cpp` — it is generated and will be overwritten.

Use the **same AP** as the ESP8266 leg, 2.4 GHz, so the two are comparable.
If `espressif32` is not yet installed, the first `pio run` downloads a toolchain
of several hundred megabytes; do not mistake that for a build.

Close the monitor once association is reported.

---

## 2. Wiring

Powered at **5.00 V into VIN**, **1 Ω** shunt in the ground return, 1× probe,
scope CH1 across the shunt.

Set the **supply current limit to 1 A or more.** This chip's Wi-Fi bursts reach
about 500 mA, roughly double the ESP8266's, and a limit set for the ESP8266 will
brown it out mid-arm.

Widen the capture window so the larger bursts cannot clip — `--imax 0.8` on the
capture script. That costs vertical resolution (7.7 mA per code), which is
irrelevant to a mean taken over 10⁶ samples.

Marker: **GPIO4** → CH2.

Node-level figures at 5 V, as on the ESP8266 leg.

---

## 3. The five arms

Identical in definition to the ESP8266 leg — see
`../ackwait-nodemcu-esp8266/README.md` §3 for the arm table, the
gateway-not-blackhole point, and the rule that each wait arm is read against the
idle baseline taken in its **own** power-save mode.

---

## 4. Sanity targets, not values to reproduce

From `../../../results/ackwait-energy/devices/esp32/results/arms_2026-08-17.txt`, at
5.00 V. Taken in fixed-arm mode — see `../README.md`.

| Arm | mA | mJ over 500 ms | increment over its own idle |
|---|---|---|---|
| 1 radio off | 50 | 125 | — |
| 2 idle, PS on | 51.55 | 129 | — |
| 3 idle, PS off | 127.92 | 320 | — |
| 4 wait, PS on | 76.14 | 190 | **61 mJ** |
| 5 wait, PS off | 128.83 | 322 | **2 mJ** (within run-to-run variation) |

Arm 2 is worth a note: the PSU display reads 51–55 mA with brief excursions to
58–60, while the scope mean is 51.55 mA against a median of 46.2 and a floor of
46.2 with peaks to 215.4. Take the **scope mean**. A PSU display cannot average
a distribution with that shape.

The conclusion matches the ESP8266 leg exactly, on hardware that shares almost
nothing with it: with power save on, waiting is expensive; with it off, waiting
costs nothing measurable because the radio was already at full receive. The cost
of waiting is the doze opportunity destroyed, and it is a property of the radio
policy rather than of the stack.

**Record the power-save mode with every number.**

---

## 5. What is not here

The `-D FIXED_ARM=n` mode, which produced the published Table IV. It remains in
`../../shared/ackwait-energy/main.cpp`. See `../README.md`.
