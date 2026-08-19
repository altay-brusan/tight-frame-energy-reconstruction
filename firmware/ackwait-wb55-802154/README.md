# NUCLEO-WB55RG, IEEE 802.15.4 — **scaffold, not a measurement**

> **This leg has never been run.** No number in the manuscript rests on it; the
> supplementary material lists it under *Measurements that remain open*. What is
> here is the arm state machine and the marker discipline, written so that the
> radio work is the only thing left to do. Do not cite anything from this folder.

Unlike every other folder here, this one is **hand-authored**. `../generate.py`
does not touch it, because there is no shared 802.15.4 source to derive from.

---

## Why the leg matters

Both measured radio legs are Wi-Fi system-on-chips, and they share a beacon
discipline. What the acknowledgement wait costs there is set by the delivery
traffic indication schedule — a property of 802.11. A low-power personal-area
radio creates its doze opportunity differently, so this is the one target that
could **overturn** the reported result rather than merely repeat it. The
expectation, stated in the supplement, is that it dozes at microamp scale.

---

## What is missing, and why there is no `platformio.ini`

The radio calls. On the STM32WB55 the 802.15.4 MAC runs on **CPU2**, the
Cortex-M0+, behind ST's coprocessor binary, and is driven through the MAC
802.15.4 API of STM32CubeWB. The Arduino core exposes none of it, so a
PlatformIO Arduino project cannot do the radio part at all.

`src/arms_802154.c` is therefore portable C99 with **no HAL, no Arduino, no ST
headers**. Everything platform-specific arrives through a `wb_rf_iface_t` the
caller supplies — the same shape as `bench_core.h` in the encoder experiment, and
for the same reason.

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
   `Mac_802_15_4_RFD` example for the NUCLEO-WB55RG. Flash the matching
   **`stm32wb5x_802_15_4_fw.bin`** coprocessor binary first — nothing works
   until CPU2 is running the right stack.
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
4. Call `arms_run_all(&rf)` in a loop. Marker on **PA8**, as on the encoder
   builds, so one scope setup reads every experiment in this repository.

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

That attribute is what this leg is really measuring, and it plays the role the
power-save mode plays on the Wi-Fi legs. **Report its value with any result**,
exactly as the Wi-Fi legs report the power-save mode.

Compare 4-vs-2 and 5-vs-3, and **only within this leg**. A 5 V node-level Wi-Fi
current and a 3.3 V MCU-rail 802.15.4 current are not the same quantity and must
never be tabulated together.

---

## Measuring it

99.2 Ω at **JP3 / VDD_MCU**, as for the encoder builds on this board — see
`../encoder-wb55-cortex-m4f-hardfloat/README.md` §2. If the radio really does
doze at microamp scale, expect to need a larger shunt still, or a proper
current-measurement instrument; at that scale a live USB cable would swamp the
reading entirely, which is exactly why the marker-pulse method is used here.
