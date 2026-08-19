/* arms_802154.c -- the five ACK-wait arms for an IEEE 802.15.4 radio.
 *
 * Artifact component: code/firmware-per-device/ackwait-wb55-802154/.
 * Read arms_802154.h first: it carries the arm table, the marker discipline and
 * the reason this leg is hand-authored rather than generated.
 *
 * Portable C99.  No HAL, no Arduino, no ST headers.  Everything the radio does
 * arrives through the wb_rf_iface_t the caller supplies, so this file compiles
 * on the host as well as on the target and can be exercised against a stub.
 */
#include "arms_802154.h"

/* Busy-wait on the caller's tick.  Deliberately not a sleep: the arms measure
 * what the RADIO draws while the application waits, and putting the core into
 * a low-power mode here would change what is being measured and would differ
 * from the Wi-Fi legs, which yield rather than sleep. */
static void wait_ms(const wb_rf_iface_t *rf, uint32_t ms)
{
    uint32_t t0 = rf->millis();
    while ((rf->millis() - t0) < ms) {
        /* spin */
    }
}

static void say(const wb_rf_iface_t *rf, const char *s)
{
    if (rf->print) {
        rf->print(s);
    }
}

/* N short pulses to announce arm N, then a settling gap before the plateau.
 * 30 ms high / 30 ms low is the same cadence the Wi-Fi legs and the encoder
 * staircase use, so one scope setup reads all of them. */
static void announce(const wb_rf_iface_t *rf, uint8_t arm)
{
    for (uint8_t i = 0; i < arm; i++) {
        rf->marker(1);
        wait_ms(rf, 30u);
        rf->marker(0);
        wait_ms(rf, 30u);
    }
    wait_ms(rf, 200u);
}

/* Bring the radio to the state arm `arm` is defined by.  Returns 0 on success.
 *
 * The association check is not a formality.  Arms 2 to 5 are all defined
 * against an associated node, and an unassociated one draws a steady,
 * plausible, and entirely meaningless current. */
static int enter_arm(const wb_rf_iface_t *rf, uint8_t arm)
{
    if (arm == 1u) {
        return rf->radio_off();
    }

    int rc = rf->radio_on_and_associate();
    if (rc != 0) {
        return rc;
    }
    /* Arms 2 and 4 let the receiver drop between transactions; 3 and 5 hold it
     * up.  This single attribute is the whole difference between the pairs. */
    return rf->set_rx_on_when_idle((arm == 3u) || (arm == 5u));
}

uint8_t arms_run_one(const wb_rf_iface_t *rf, uint8_t arm)
{
    if ((arm < 1u) || (arm > 5u)) {
        return arm;
    }

    if (enter_arm(rf, arm) != 0) {
        say(rf, "ARM FAILED TO ENTER ITS STATE -- do not record this plateau\r\n");
        return arm;
    }

    announce(rf, arm);
    rf->marker(1);

    uint32_t t_end = rf->millis() + ARM_WINDOW_MS;
    while (rf->millis() < t_end) {
        if (arm <= 3u) {
            /* Idle in LONG chunks.  Short sleeps never let a duty-cycled
             * receiver reach its low state, which makes the rx-off-when-idle
             * baseline read like the rx-always-on one -- the exact artefact
             * that had to be corrected on the ESP8266 leg. */
            wait_ms(rf, ARM_WAIT_MS);
        } else {
            /* One frame out with no acknowledgement requested, then the wait.
             * AckRequest must be FALSE: this experiment measures what the
             * application-level wait costs, and a MAC-level acknowledgement
             * would end it in microseconds and measure nothing. */
            if (rf->send_no_ack() != 0) {
                rf->marker(0);
                say(rf, "SEND FAILED mid-plateau -- discard this arm\r\n");
                return arm;
            }
            wait_ms(rf, ARM_WAIT_MS);
        }
    }

    rf->marker(0);
    wait_ms(rf, ARM_IDLE_MS);
    return 0u;
}

uint8_t arms_run_all(const wb_rf_iface_t *rf)
{
    say(rf, "\r\n=== 802.15.4 ACK-WAIT ARMS (count the marker pulses) ===\r\n"
            "  1  radio off                                   (floor)\r\n"
            "  2  associated, idle, macRxOnWhenIdle FALSE      (baseline)\r\n"
            "  3  associated, idle, macRxOnWhenIdle TRUE       (baseline)\r\n"
            "  4  send + 500 ms wait, macRxOnWhenIdle FALSE    <- key\r\n"
            "  5  send + 500 ms wait, macRxOnWhenIdle TRUE     <- key\r\n"
            "Compare 4-vs-2 and 5-vs-3, and only within this leg.\r\n"
            "Close this terminal before measuring -- USB adds current.\r\n\r\n");

    for (uint8_t a = 1u; a <= 5u; a++) {
        uint8_t bad = arms_run_one(rf, a);
        if (bad != 0u) {
            return bad;
        }
    }
    return 0u;
}
