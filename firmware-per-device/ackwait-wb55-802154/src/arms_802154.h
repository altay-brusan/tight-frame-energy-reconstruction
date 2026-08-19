/* ============================================================================
 * arms_802154.h -- the five ACK-wait arms for an IEEE 802.15.4 radio.
 *
 * Artifact component: code/firmware-per-device/ackwait-wb55-802154/.
 *
 * HAND-AUTHORED, NOT GENERATED, AND NOT YET MEASURED.  Every other folder under
 * code/firmware-per-device/ is derived from a shared source by ../generate.py.
 * This one is not, because there is no shared 802.15.4 source to derive from:
 * the leg has never been run.  The supplementary material lists it under
 * "Measurements that remain open", and nothing in the manuscript rests on it.
 *
 * WHY IT EXISTS.  The two measured legs are Wi-Fi system-on-chips, and they
 * share a beacon discipline: what the acknowledgement wait costs there is set
 * by the delivery traffic indication schedule, which is a property of 802.11.
 * A low-power personal-area radio creates its doze opportunity differently, so
 * it is the one target that could overturn the reported result rather than
 * merely repeat it.  This file is the arm state machine and the marker
 * discipline for that target, written so the radio work is the only thing left.
 *
 * WHAT IS DELIBERATELY MISSING.  The radio calls.  On the STM32WB55 the
 * 802.15.4 MAC runs on CPU2 (the Cortex-M0+) behind ST's coprocessor binary and
 * is driven through the MAC 802.15.4 API of STM32CubeWB.  The Arduino core does
 * not expose any of it, which is why this folder carries no platformio.ini.
 * Supply a `wb_rf_iface_t` against that API and the arms run unchanged; see
 * README.md for which CubeWB example to start from.
 *
 * THE ARM MAPPING, AND THE ONE SUBSTANTIVE CHOICE IN IT.  Arms 1, 4 and 5 carry
 * over from the Wi-Fi legs unchanged.  Arms 2 and 3 do not, because 802.15.4
 * has no "power save" in the 802.11 sense.  Its equivalent is the PIB attribute
 * macRxOnWhenIdle: false lets the receiver go down between transactions, true
 * holds it up.  That attribute is therefore what arms 2 and 4 set false and
 * arms 3 and 5 set true, and it is the parameter this leg is really measuring.
 * Report its value with any result, exactly as the Wi-Fi legs report the
 * power-save mode.
 *
 *   1  radio off                                     (floor)
 *   2  associated, idle, macRxOnWhenIdle = FALSE     (baseline)
 *   3  associated, idle, macRxOnWhenIdle = TRUE      (baseline)
 *   4  send + 500 ms wait, macRxOnWhenIdle = FALSE   <- key
 *   5  send + 500 ms wait, macRxOnWhenIdle = TRUE    <- key
 *
 * The comparisons that matter are 4-vs-2 and 5-vs-3, as on the Wi-Fi legs:
 * does WAITING cost more than merely being associated and idle?  Compare arms
 * only within this leg.  A 5 V node-level Wi-Fi current and a 3.3 V MCU-rail
 * 802.15.4 current are not the same quantity and must never be tabulated
 * together.
 *
 * MARKER DISCIPLINE, identical to the measured legs: N short pulses announce
 * arm N, then the marker sits HIGH for the whole measurement window.  Count the
 * pulses on one scope channel, take the mean current over the plateau on the
 * other.  This is what lets the measurement be taken with USB unplugged, which
 * matters more here than on the ESPs: a live USB cable is a second supply that
 * bypasses the current path, and at the microamp scale this radio is expected
 * to reach, it would swamp the reading entirely.
 * ==========================================================================*/
#ifndef ARMS_802154_H
#define ARMS_802154_H

#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

/* Everything platform-specific, supplied by the caller.  The same shape as
 * bench_core.h in the encoder experiment, and for the same reason: nothing in
 * this file should know your pin names, your UART instance or your clock tree.
 *
 * Every function returns 0 on success and non-zero on failure.  Failures are
 * not ignored: an unassociated node cannot doze against a superframe schedule,
 * so it sits at full receive and produces a plausible-looking number that means
 * nothing.  That failure mode already cost this project a measurement round on
 * the Wi-Fi side; here it is checked. */
typedef struct {
    void     (*marker)(int high);        /* drive the marker GPIO high/low     */
    void     (*print)(const char *s);    /* one line to the console, or NULL   */
    uint32_t (*millis)(void);            /* free-running millisecond tick      */

    int (*radio_off)(void);              /* arm 1: MAC and PHY fully down      */
    int (*radio_on_and_associate)(void); /* arms 2-5: up and associated        */
    int (*set_rx_on_when_idle)(int on);  /* the PIB attribute named above      */
    int (*send_no_ack)(void);            /* one data frame, AckRequest FALSE   */
} wb_rf_iface_t;

/* Length of one measurement plateau and of the gap between plateaus, in ms.
 * The plateau is long relative to the wait so that a slowly-averaging
 * instrument settles on a real mean rather than on an excursion. */
#define ARM_WINDOW_MS  10000u
#define ARM_IDLE_MS     3000u
#define ARM_WAIT_MS       500u   /* the acknowledgement timeout under test */

/* Walks arms 1..5 once, in order, announcing each on the marker GPIO.
 * Returns 0 if every arm ran, or the number of the first arm that failed.
 * Call it in a loop to repeat the staircase indefinitely. */
uint8_t arms_run_all(const wb_rf_iface_t *rf);

/* One arm, for re-running a single plateau without the other four. */
uint8_t arms_run_one(const wb_rf_iface_t *rf, uint8_t arm);

#ifdef __cplusplus
}
#endif
#endif /* ARMS_802154_H */
