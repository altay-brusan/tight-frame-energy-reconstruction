# NUCLEO-WB55RG, IEEE 802.15.4 — **scaffold, not a measurement**

> **This leg has never been run.** No number in the manuscript rests on it; the
> supplementary material lists it under *Measurements that remain open*. What is
> here is the arm state machine and the marker discipline, written so that the
> radio work is the only thing left to do. Do not cite anything from this folder.

Unlike every other folder here, this one is **hand-authored**. `../../generate.py`
does not touch it, because there is no shared 802.15.4 source to derive from.
There is no `results/ackwait-energy/devices/wb55-802154/` either, for the same
reason: nothing has been measured.

---

## Why this leg matters

Experiment 2 asks what *waiting* costs. Both measured legs are Wi-Fi
system-on-chips, and they share a beacon discipline: the doze opportunity the
wait destroys is created there by the delivery traffic indication schedule,
which is a property of 802.11. A low-power personal-area radio creates that
opportunity differently, so this is the one target that could **overturn** the
reported result rather than merely repeat it.

The ESP8266 answered the question twice on one chip, selected by one stack
parameter: with power save off the radio listens through the whole wait, and
with it on the radio partly dozes and the wait costs 39 mJ above idle.

The expected answer on 802.15.4 is **doze, at microamp scale**. That expectation
is precisely why the measurement is worth taking: it pins the *other end* of the
platform-dependence axis, and platform dependence is the paper's thesis. A
predictable result is not the same as a measured one, and the figure carries the
thesis whichever way it comes out. If the measurement instead shows the radio
listening through the wait, **verify that it genuinely entered a low-power state
before believing it**.

---

## What is needed to run it

### The coprocessor binary — decide this first

The WB55's radio is driven by the on-board Cortex-M0+ running ST's firmware, so
the first decision is which coprocessor binary to flash. In order of preference:

1. **802.15.4 MAC firmware** — `stm32wb5x_Mac_802_15_4_fw.bin` from STM32CubeWB.
   Closest to a raw, controllable MAC. Two things to verify before committing:
   which binary is current, and whether the application-side MAC API exposes
   ACK-request / no-ACK **per frame**. Without that, the experiment's central
   manipulation is not available at all.
2. **BLE** — easier to bring up, but the connection interval imposes its own
   wake schedule. Acceptable as a fallback *provided the interval is fixed and
   reported as part of the result*, not treated as noise.

Flash it with **STM32CubeProgrammer 2.23.0** following the FUS procedure — see
AN5185 and the CubeWB release notes. This is a different and more delicate
operation than flashing the application core; read the note before starting.

### Then the bench

- **Pin the ST-Link serial**, as everywhere else in this project: the Nucleo's
  own probe is `066DFF485648756687033119`. Two probes are attached to this
  machine and an unpinned operation takes whichever enumerates first.
- **Measure at the IDD jumper JP3** (UM2819), so the ST-Link and the LEDs are
  excluded. Same measurement point as the encoder builds on this board — see
  `../encoder-wb55-cortex-m4f-hardfloat/README.md` §2.
- **Shunt: 99.2 Ω**, not the 1 Ω used on the ESP nodes. If the expectation of
  microamp sleep is right, this rail is far below a milliamp and 1 Ω would put
  the signal under the noise floor — exactly the fault that produced a spurious
  reading in the Experiment 1 session. At that scale a live USB cable would
  swamp the reading entirely, which is why the marker-pulse method is used here.
- **Marker GPIO: PA8**, as in Experiment 1, so one scope setup reads every
  experiment in this repository and the arm-identification convention is
  unchanged.

---

## Why there is no `platformio.ini`

The 802.15.4 MAC lives on CPU2 behind ST's coprocessor binary and the Arduino
core exposes none of it, so a PlatformIO Arduino project cannot do the radio
part at all.

`src/arms_802154.c` is therefore portable C99 with **no HAL, no Arduino, no ST
headers**. Everything platform-specific arrives through a `wb_rf_iface_t` the
caller supplies — the same shape as `bench_core.h` in the encoder experiment,
and for the same reason.

```c
typedef struct {
    void     (*marker)(int high);
    void     (*print)(const char *s);
    uint32_t (*millis)(void);

    int (*radio_off)(void);               /* arm 1 */
    int (*radio_on_and_associate)(void);  /* arms 2-5 */
    int (*set_rx_on_when_idle)(int on);   /* the PIB attribute, see below */
    int (*send_no_ack)(void);             /* one data frame, AckRequest FALSE */
} wb_rf_iface_t;
```

It compiles and runs on the host against a stub, warning-clean under
`-Wall -Wextra -Wpedantic -Wconversion`, which is how the arm sequencing was
checked without hardware.

---

## How to finish it

1. Install **STM32CubeWB** and start from the `Mac_802_15_4_FFD` /
   `Mac_802_15_4_RFD` example for the NUCLEO-WB55RG, with the coprocessor binary
   already flashed per above.
2. Get the example associating to a coordinator and sending one data frame.
   Confirm that before touching this file.
3. Implement the four radio callbacks against the MAC API:
   - `radio_off` — MAC and PHY fully down, not merely idle.
   - `radio_on_and_associate` — return non-zero if association fails. Do not
     skip this: an unassociated node cannot doze against a superframe schedule,
     so it sits at full receive and produces a plausible-looking number that
     means nothing. That failure mode already cost this project a measurement
     round on the Wi-Fi side.
   - `set_rx_on_when_idle` — set the `macRxOnWhenIdle` PIB attribute.
   - `send_no_ack` — one data frame with **AckRequest FALSE**. A MAC-level
     acknowledgement would end the wait in microseconds and measure nothing.
4. Call `arms_run_all(&rf)` in a loop.

---

## The arm mapping, and the one substantive choice in it

Arms 1, 4 and 5 carry over from the Wi-Fi legs unchanged. Arms 2 and 3 do not,
because 802.15.4 has no "power save" in the 802.11 sense. Its equivalent is the
PIB attribute **`macRxOnWhenIdle`**: false lets the receiver go down between
transactions, true holds it up.

| Pulses | Arm | |
|---|---|---|
| 1 | radio off | floor |
| 2 | associated, idle, `macRxOnWhenIdle` **false** | baseline |
| 3 | associated, idle, `macRxOnWhenIdle` **true** | baseline |
| 4 | send + 500 ms wait, `macRxOnWhenIdle` **false** | **key** |
| 5 | send + 500 ms wait, `macRxOnWhenIdle` **true** | **key** |

The ordering, marker convention and window lengths deliberately match
`../../shared/ackwait-energy/main.cpp`, so the Wi-Fi and 802.15.4 legs produce
directly comparable tables. Reuse them rather than inventing new ones.

That attribute is what this leg is really measuring, and it plays the role the
power-save mode plays on the Wi-Fi legs. **Report its value with any result**,
exactly as the Wi-Fi legs report the power-save mode.

Compare 4-vs-2 and 5-vs-3, and **only within this leg**. A 5 V node-level Wi-Fi
current and a 3.3 V MCU-rail 802.15.4 current are not the same quantity and must
never be tabulated together.

---

## A related note on the receiver

For the later loss sweep — Experiment 3, not part of this artifact — the
802.15.4 receiver is the **MB1293 USB dongle** from the P-NUCLEO-WB55 pack,
plugged into the PC, not a second Nucleo. Experiment 2 needs no receiver at all:
the whole design is to wait for a reply that never comes.

## And the logger

`../../instruments/logger-wb55/` turns this same Nucleo into a 12-bit
shunt-voltage logger for the **ESP** measurement, for when the Rigol is not to
hand. It shares the board and nothing else, which is why it is filed under
`instruments/` rather than here. Flashing it **overwrites whatever else is on
this Nucleo** — reflash from `../../shared/encoder-energy/` before resuming
Experiment 1 work on this board.
