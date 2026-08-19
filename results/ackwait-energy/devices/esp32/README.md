# ESP32 — Experiment 2

**Status: MEASURED, 17 Aug 2026 — all five arms.** The report is
`results/arms_2026-08-17.txt`, with five scope captures under `results/scope/`.
Everything below is the procedure that produced it, kept in full so the run can
be repeated or challenged.

The ESP32 leg exists to answer the same question as the ESP8266 leg on a chip
whose wait is a *genuine* blocking receive rather than a yielding delay. If the
two agree, the ESP8266's `delay()`-based wait is vindicated as an honest
equivalent and the result is a property of WiFi rather than of one Arduino core.
If they disagree, that disagreement is itself the finding.

**There is no firmware in this folder, and there must not be.** The firmware is
`../../../../firmware/shared/ackwait-energy/main.cpp` — the same source the ESP8266 leg uses. That is the
entire point of this leg: the two boards are only comparable if the state
machine, the arm ordering, the window lengths and the destination are identical,
and the only differences are the ones the platform forces. See
`../../../encoder-energy/devices/wb55-cortex-m4f/README.md` §5 for what happened
in this project the last time two builds were allowed to drift apart.

---

## 1. Build

From `code/firmware/shared/ackwait-energy/`:

```
pio run -e esp32 -t upload -t monitor
```

Board `esp32dev` in `../../platformio.ini` — change it to your exact board if
different.

**On a machine without `espressif32` installed**, the first `pio run -e esp32`
downloads a toolchain of a few hundred megabytes. Allow for it, and do not
mistake the download for a build failure.

Set `SSID` and `PASS` at the top of `../../../../firmware/shared/ackwait-energy/main.cpp` first.

---

## 2. How this chip differs, and why

| | ESP8266 | ESP32 |
|---|---|---|
| the 500 ms wait | `WiFiUDP` send + `delay(500)` | BSD socket, `recvfrom()` with `SO_RCVTIMEO` |
| what blocks | nothing; `delay()` yields to the system task | the FreeRTOS task genuinely blocks and is off the CPU |
| power-save call | `WiFi.setSleepMode(WIFI_MODEM_SLEEP / WIFI_NONE_SLEEP)` | `esp_wifi_set_ps(WIFI_PS_MIN_MODEM / WIFI_PS_NONE)` |
| marker pin | GPIO 5 (D1) | **GPIO 4** |

The ESP8266 has no BSD socket layer to block in (lwIP built with
`LWIP_SOCKET=0`, no RTOS task to suspend), which is why its wait is a yielding
delay. Here a real blocking receive is available and is used. Both must have the
same *meaning*: the application has published and is doing nothing until the
acknowledgement deadline passes, and what is measured is what the radio does
during that nothing.

**On neither chip may the wait be a `parsePacket()` busy poll.** A hot CPU makes
every arm look like A-listen, which would confirm our own hypothesis out of an
artefact.

---

## 3. Wiring

Same measurement plane as the ESP8266 leg, and it should be set up identically
so the two are comparable:

- **Shunt: 1 Ω**, in the supply line. This is a tens-of-milliamps node; the
  99.2 Ω shunt used on the WB55 in Experiment 1 belongs on a sub-milliamp MCU
  rail and would brown this board out.
- **Power** from the bench supply. Record the rail voltage and the point of
  injection (Vin at 5 V, or 3V3 directly) — the ESP8266 numbers are node-level
  at 5 V into Vin, including regulator overhead, and a different injection point
  is not comparable to them without saying so.
- **Marker: GPIO 4.** Scope CH2, 1 V/div, trigger rising.
- **Scope CH1** across the shunt, DC coupled, 50 mV/div so TX spikes do not clip.
- **Serial** at 115200 to confirm association — then close it. USB traffic adds
  current.
- **AP**: 2.4 GHz. Record the DTIM interval; it sets the doze schedule that arm 4
  measures. Ideally use the same AP as the ESP8266 run.
- **No peer node.** The firmware publishes to the gateway on port 9999, which
  always ARP-resolves (so the packet really leaves the radio) and never answers.

---

## 4. What to record

The five arms are announced by marker pulses:

| Pulses | Arm |
|---|---|
| 1 | WiFi off (floor) |
| 2 | associated, idle, PS on |
| 3 | associated, idle, PS off |
| 4 | **send + 500 ms wait, PS on** |
| 5 | **send + 500 ms wait, PS off** |

Record the mean current in each plateau (mean-over-window, never by eye), the
arm-4 beacon sawtooth period, the supply voltage, and the measured shunt value.
The comparisons that matter are 4-vs-2 and 5-vs-3.

### Sanity checks that catch a bad run

1. **Arm 1 must be clearly the lowest arm.** If it is not, the radio did not
   actually power down and nothing else is trustworthy.
2. **Arm 2 must decay** as modem sleep engages, and **must differ from arm 3**.
   If arms 2 and 3 are equal, power-save is not being switched and arms 4 and 5
   measure the same thing twice.
3. **Arm 5 should sit at full RX current.** A blocking `recvfrom()` with
   power-save off has no mechanism to be cheap; if it is, suspect the socket
   never opened — check the serial output for `socket() FAILED`.
4. **Serial monitor closed** during every reading.
5. **Compare against the ESP8266 result** before believing either. The headline
   ESP8266 finding is that both regimes exist on one chip, selected by the
   power-save flag. If this board shows only one regime, find out why before
   reporting it.

The 17 Aug run is recorded in `results/arms_2026-08-17.txt`, in the same form as
`../esp8266/results/arms_2026-08-17.txt` — arms, currents, verdict, caveats. A
re-run goes beside it, named for its own date; nothing here is overwritten.

## 5. What the run found

All five arms completed. Node-level, 5.00 V into VIN, 1 Ω shunt:

| Arm | State | Current |
|---|---|---|
| 1 | WiFi off | 50 mA, flat (PSU) |
| 2 | associated idle, PS on | 51.55 mA mean (scope) |
| 3 | associated idle, PS off | 127.92 mA mean (scope) |
| 4 | send + 500 ms wait, PS on | 76.14 mA mean (scope, two runs 0.6 % apart) |
| 5 | send + 500 ms wait, PS off | 128.83 mA mean (scope) |

Both regimes appear on this chip too, selected by the power-save flag, which is
the ESP8266 finding reproduced on a genuine blocking `recvfrom()` rather than a
yielding `delay()`. Two lessons from the run are recorded in the results file
and are worth reading before repeating it: the PSU display cannot be trusted on
the bursty arms (2, 4, 5 — scope required), and this leg established the true
beacon-wake period, which the ESP8266 captures had misreported.

---

## 6. Reproducing the measured run

**Firmware: `../../../../firmware/shared/ackwait-energy/main.cpp`, the only copy** — the same file the
ESP8266 leg builds, which is the entire point of this leg. What differs on this
chip is `#if`-bracketed inside it: the wait is a blocking `recvfrom()` with
`SO_RCVTIMEO` set to the same 500 ms, power save is `esp_wifi_set_ps()`, and the
marker pin is GPIO 4.

**One arm per binary, selected at compile time.** Run from `ackwait-energy/`:

| Arm | State | Build and flash |
|---|---|---|
| 1 | Wi-Fi off (floor) | `PLATFORMIO_BUILD_FLAGS="-D FIXED_ARM=1" pio run -e esp32 -t upload` |
| 2 | associated idle, PS on | `PLATFORMIO_BUILD_FLAGS="-D FIXED_ARM=2" pio run -e esp32 -t upload` |
| 3 | associated idle, PS off | `PLATFORMIO_BUILD_FLAGS="-D FIXED_ARM=3" pio run -e esp32 -t upload` |
| 4 | send + 500 ms wait, PS on | `PLATFORMIO_BUILD_FLAGS="-D FIXED_ARM=4" pio run -e esp32 -t upload` |
| 5 | send + 500 ms wait, PS off | `PLATFORMIO_BUILD_FLAGS="-D FIXED_ARM=5" pio run -e esp32 -t upload` |

Add `--upload-port COMx` when more than one board is attached. This is the exact
form the 17 Aug run used; its report is `results/arms_2026-08-17.txt` and its
captures are in `results/scope/`.

`pio` is not on PATH on the author's machine; invoke it as
`~/.platformio/penv/Scripts/pio.exe`, or work in the PlatformIO IDE terminal.
