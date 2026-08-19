# Experiment 2 — what waiting for an acknowledgement costs

**What this measures.** When the application blocks waiting for an
acknowledgement that never arrives, **does the radio stay powered?**

- **A-listen** — the radio stays in RX through the wait. Waiting is expensive,
  so sending redundancy once and never waiting can beat retransmission.
- **A-doze** — the radio sleeps between beacons. Waiting is cheap, and ARQ wins
  at every loss rate.

Published estimates of a 500 ms ACK wait on the ESP8266 differ by **5×** (≈7.5 mJ
against ≈35 mJ). Nothing but an instrument settles it.

**No peer board is needed anywhere in this experiment.** The firmware
deliberately publishes to a destination that will never answer — a working
receiver would end the wait and destroy the measurement.

---

## Layout, and the one rule that governs it

```
ackwait-energy/
  platformio.ini      THE build file: one source -> both WiFi targets
  firmware/           THE SHARED SOURCE (main.cpp), built unchanged for both
  scope_capture.py    Rigol MSO8104 capture over USBTMC; same for every node
  devices/
    esp8266/          MEASURED. wiring, procedure, results
    esp32/            wiring, procedure and the 17 Aug five-arm results
    wb55-802154/      not yet implemented; what would be needed
```

**The firmware exists exactly once, in `firmware/`.** Device folders hold the
build invocation, the wiring, what to record and what was recorded — no code.
The two WiFi legs are only comparable if the state machine, arm ordering, window
lengths and destination are identical, and the only differences are the ones the
platform forces. (In this project, two builds drifting apart in source already
invalidated a published measurement round; see
`../encoder-energy/devices/wb55-cortex-m4f/README.md` §5.)

---

## The five arms

The marker GPIO pulses N times to announce arm N, then holds HIGH for the
plateau.

| Pulses | Arm |
|---|---|
| 1 | WiFi off (floor) |
| 2 | associated, idle, power-save ON |
| 3 | associated, idle, power-save OFF |
| 4 | **send + 500 ms wait, power-save ON** |
| 5 | **send + 500 ms wait, power-save OFF** |

**The comparisons that matter are 4-vs-2 and 5-vs-3**: does *waiting* cost more
than merely being associated and idle? Arms 2 and 3 are the baselines that make
that a controlled question rather than a measurement of "a radio being on".

Each wait plateau contains one short TX burst per 500 ms (about eight per
window). That is not contamination — it mirrors a real publish-and-wait cycle
and is part of the cost being measured.

---

## Why the wait is implemented differently per chip

This is the only genuine divergence in the shared source, and it is forced by the
platform:

- **ESP32** — BSD socket, `recvfrom()` with `SO_RCVTIMEO`. The FreeRTOS task
  genuinely blocks.
- **ESP8266** — the Arduino core has **no BSD socket layer** (lwIP built with
  `LWIP_SOCKET=0`, no RTOS task to suspend), so `recvfrom()` does not exist.
  The firmware sends via `WiFiUDP` and then `delay(500)`, which yields to the
  system task and so permits modem sleep — that platform's honest equivalent of
  a blocking wait.

Both must mean the same thing: *the application has published and is doing
nothing until the deadline passes*. Say this in the paper's methods.

**On neither chip may the wait be a `parsePacket()` busy poll.** An earlier
revision did exactly that, and a hot CPU makes every arm look like A-listen — a
confident confirmation of our own hypothesis manufactured out of an artefact.

---

## Building and running

From this directory:

```
pio run -e esp8266 -t upload -t monitor      # the board the paper's figures use
pio run -e esp32   -t upload -t monitor      # the second SoC leg
```

1. Set `SSID` / `PASS` at the top of `firmware/main.cpp` (redacted in the
   published artifact).
2. The never-answered publish goes to the **gateway, port 9999**, by default.
   The gateway always ARP-resolves, so the packet genuinely leaves the radio, and
   an unconnected UDP socket ignores any ICMP port-unreachable reply. Do **not**
   revert to an unoccupied ".254" address: it never ARP-resolves, so lwIP quietly
   queues the datagram, nothing is transmitted, and ARP retries pollute the
   plateau. Override with `BLACKHOLE_IP_OVERRIDE` only for a host you know is
   present at L2 and silent on the port.
3. Wire the scope: **1 Ω shunt** in the node's supply line (this is a
   tens-of-milliamps plane; the 99.2 Ω shunt used in Experiment 1 belongs on a
   sub-milliamp MCU rail). CH1 across the shunt, DC coupled, 50 mV/div so the
   ~300 mV TX spikes do not clip. CH2 on the marker pin — **GPIO 5 (D1)** on the
   ESP8266, **GPIO 4** on the ESP32 — 1 V/div, trigger rising.
4. Confirm association on the serial monitor, then **close the monitor**. USB
   traffic adds current.

`scope_capture.py` automates the capture: it configures both channels, records a
full arm cycle in roll mode, downloads the traces and prints per-arm statistics.
It reaches the Rigol MSO8104 by USBTMC through `pyvisa` + `pyvisa-py`, which
needs the WinUSB driver bound to the scope with Zadig first.

```
py -3 scope_capture.py --seconds 115 --outdir devices/esp8266/results/scope
```

---

## Reading the result

| Arm 4 looks like | Verdict |
|---|---|
| flat ~65–75 mA, close to arm 5 | **A-listen.** The radio does not sleep through the wait |
| ~15 mA baseline with ~70 mA spikes every ~100 ms | **A-doze.** Waiting is cheap |
| arm 4 ≈ arm 2 | strongest form of A-doze |

Zoom to 20 ms/div on arm 4 and measure the **beacon sawtooth period** — that is
the DTIM interval, and it is part of the result, not a nuisance parameter: it
sets the doze schedule being measured. Report it.

---

## Where the results stand

**ESP8266 — measured, 14 Aug 2026.** Both regimes exist on the same hardware,
selected by one stack parameter:

- **power-save off → A-listen**: 78 mA / 390 mW through the wait; a 500 ms wait
  costs ≈195 mJ.
- **power-save on → partial doze**: mean ≈45 mA against 28 mA PS-on idle, so
  waiting still costs ≈+17 mA ≈ 42 mJ per 500 ms wait — far below full listen,
  but not free.
- Fire-and-forget skips the wait entirely and idles at the 26 mA floor.

The paper should therefore report a crossover **surface** with the power-save
mode as the dominating parameter, treat the doze variant as the strong baseline,
and note that deployments running with power-save disabled — common, for latency
reasons — sit in the A-listen regime. Full numbers, caveats and the scope-capture
status: [`devices/esp8266/README.md`](devices/esp8266/README.md).

**ESP32 — not measured.** Same firmware, `-e esp32`, marker GPIO 4. Note that the
`espressif32` platform is not installed on this machine, so the first build
downloads a toolchain. See [`devices/esp32/README.md`](devices/esp32/README.md).

**WB55 / 802.15.4 — not implemented.** The opposite radio profile, where the
expected answer is A-doze at microamps; measuring it pins the other end of the
platform-dependence axis that is the paper's thesis. What is needed:
[`devices/wb55-802154/README.md`](devices/wb55-802154/README.md).
