/* host_stub_test.c -- proves arms_802154.c compiles and walks all five arms.
 *
 * Artifact component: firmware/devices/ackwait-wb55-802154/src/.
 *
 * The 802.15.4 leg has no hardware behind it, so this is the only check the
 * scaffold gets. It supplies a wb_rf_iface_t whose radio callbacks all succeed
 * and whose clock fast-forwards, then asserts arms_run_all() reaches the end.
 * It verifies sequencing and nothing about a radio.
 *
 * Invoke, from this directory:
 *   gcc -std=c99 -Wall -Wextra -Wpedantic -Wconversion -I.  *       host_stub_test.c arms_802154.c -o host_stub_test && ./host_stub_test
 *
 * Expected: "arms_run_all -> 0 (0 = every arm ran)", warning-clean.
 */
#include <stdio.h>
#include "arms_802154.h"
static uint32_t t = 0;
static uint32_t ms(void) { return t += 5; }          /* fast-forward clock */
static void mk(int h) { (void)h; }
static void pr(const char *s) { (void)s; }
static int off(void) { return 0; }
static int assoc(void) { return 0; }
static int rxidle(int on) { (void)on; return 0; }
static int snd(void) { return 0; }
int main(void) {
    wb_rf_iface_t rf = { mk, pr, ms, off, assoc, rxidle, snd };
    uint8_t bad = arms_run_all(&rf);
    printf("arms_run_all -> %u (0 = every arm ran)\n", bad);
    return bad != 0;
}
