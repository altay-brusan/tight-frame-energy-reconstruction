# NUCLEO-WB55RG on 802.15.4 — Experiment 2, the opposite radio profile

**Status: NOT YET MEASURED, AND NOT YET IMPLEMENTED.** There is no firmware for
this leg. This folder describes what is needed. `logger-wb55/` in here is an
unrelated instrument — see the bottom of this file.

---

## Why this leg matters

Experiment 2 asks what *waiting* costs. The ESP8266 answered it for WiFi, and
answered it twice: with power-save off the radio listens through the whole wait
(A-listen, ~78 mA, ~195 mJ per 500 ms), and with power-save on it partially
dozes (mean ~45 mA, still ~42 mJ above idle). Both regimes on one chip, selected
by one stack parameter.

The expected answer on 802.15.4 is **A-doze at microamps**. That expectation is
precisely why the measurement is worth taking: it pins the *other end* of the
platform-dependence axis, and platform dependence is the paper's thesis. A
result that is predictable is not the same as a result that is measured, and the
figure carries the thesis whichever way it comes out.

If the measurement instead shows A-listen, **verify that the radio genuinely
entered a low-power state before believing it** (ROADMAP decision table, row 3).

---

## What is needed to run it

The WB55's radio is driven by the on-board Cortex-M0+ coprocessor running ST's
firmware, so the first decision is which coprocessor binary to flash. In order
of preference (per `ROADMAP.md` §2.2):

1. **802.15.4 MAC firmware** — `stm32wb5x_Mac_802_15_4_fw.bin` from the
   STM32CubeWB package. Closest to a raw, controllable MAC. Two things to verify
   before committing: which binary is current, and whether the application-side
   MAC API exposes ACK-request / no-ACK **per frame**. Without that, the
   experiment's central manipulation is not available.
2. **BLE** — easier to bring up, but the connection interval imposes its own
   wake schedule. That is acceptable as a fallback *provided the interval is
   fixed and reported as part of the result*, not treated as noise.

Prerequisites either way:

- Flash the chosen coprocessor binary with **STM32CubeProgrammer 2.23.0**
  (`C:\Program Files\STMicroelectronics\STM32Cube\STM32CubeProgrammer`) following
  the FUS procedure — see AN5185 and the CubeWB release notes. This is a
  different and more delicate operation than flashing the application core; read
  the note before starting.
- Pin the ST-Link serial, as everywhere else in this project: the Nucleo's own
  probe is `066DFF485648756687033119`. Two probes are attached to this machine
  and an unpinned operation takes whichever enumerates first.
- **Measure at the IDD jumper JP3** (UM2819) so the ST-Link and the LEDs are
  excluded. This is the same measurement point as Experiment 1 on this board.
- **Shunt: 99.2 Ω**, not the 1 Ω used on the ESP node. If the expectation of
  microamp sleep is right, this rail is far below a milliamp and 1 Ω would put
  the signal under the noise floor — which is exactly the fault that produced a
  spurious reading in the Experiment 1 session.
- **Marker GPIO: PA8**, as in Experiment 1, so the arm-identification convention
  is unchanged.

The firmware should present the same five-arm structure as
`../../firmware/main.cpp` — radio off / idle with power-save / idle without /
send-and-wait with / send-and-wait without — so that the WiFi and 802.15.4 legs
produce directly comparable tables. Reuse that file's arm ordering, marker
convention and window lengths rather than inventing new ones.

## A related note on the receiver

For the later loss sweep (Experiment 3, not part of this artifact) the 802.15.4
receiver is the **MB1293 USB dongle** from the P-NUCLEO-WB55 pack, plugged into
the PC — not a second Nucleo. Experiment 2 needs no receiver at all: the whole
design is to wait for a reply that never comes.

---

## `logger-wb55/` — an instrument, not a device under test

`logger-wb55/` turns this same Nucleo into a 12-bit shunt-voltage data logger for
the **ESP** measurement, for when the Rigol scope is not to hand. It samples A0
(shunt) and D2 (the ESP's marker pin) and prints one CSV line per 50 ms bin over
the ST-Link VCP.

It is filed here only because it shares the board. It has nothing to do with the
802.15.4 leg described above, and flashing it **overwrites the Experiment 1
encoder benchmark** on this Nucleo — reflash from `code/encoder-energy/` before
resuming that work. See `logger-wb55/platformio.ini`.
