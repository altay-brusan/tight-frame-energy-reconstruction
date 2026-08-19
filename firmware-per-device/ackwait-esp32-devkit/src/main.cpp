/* GENERATED FILE -- DO NOT EDIT.
 * Copy of code/ackwait-energy/firmware/main.cpp,
 * with the fixed-phase / fixed-arm branches removed so that only the
 * marker-pulse path remains.
 * Device: ESP32-D0WD-V3 devkit, Wi-Fi acknowledgement wait
 * Regenerate: py code/firmware-per-device/generate.py
 * Verify:     py code/firmware-per-device/generate.py --check
 */
/* ============================================================================
 * main.cpp — Experiment 2, ACK-wait energy.  THE SHARED FIRMWARE.
 *
 * Artifact component: code/firmware-per-device/ackwait-esp32-devkit/src/ (GENERATED).
 *
 * ONE SOURCE, MANY TARGETS.  This file is a mechanical copy of
 * code/ackwait-energy/firmware/main.cpp, with the `-D FIXED_ARM` branches removed so that
 * only the marker-pulse path survives.  It is produced by
 * code/firmware-per-device/generate.py and must not be hand-edited: edit
 * the shared source and regenerate.  `generate.py --check` fails if this
 * copy has drifted, which is what keeps it comparable with the ESP8266 leg.
 * A published measurement round was already voided, on 14 Aug 2026, by two
 * builds drifting apart in source.
 *
 * Input:   your AP credentials (SSID / PASS below — REDACTED before publication;
 *          fill them in for your own bench) and nothing else.  No peer node is
 *          needed anywhere in this experiment: the firmware deliberately
 *          publishes to a destination that will never answer, because a working
 *          receiver would end the wait and destroy the measurement.
 * Output:  (1) a running commentary over serial at 115200 — read it to confirm
 *          association, then CLOSE the monitor, because USB traffic adds
 *          current to every reading that follows;
 *          (2) five current plateaus on the supply rail, each announced by N
 *          pulses on the marker GPIO (5/D1 on ESP8266, 4 on ESP32).
 * Invoke:  pio run -t upload -t monitor   from this directory.
 *          See ./platformio.ini and ./README.md.
 *
 * ---------------------------------------------------------------------------
 * WiFi ACK-WAIT ENERGY TEST  —  decides Claim 1
 *
 * ONE question: when the application blocks waiting for a reply that never
 * arrives, does the WiFi radio stay powered?
 *
 *   A-listen  -> radio stays in RX through the wait  -> the energy crossover is
 *                real, and analog redundancy can beat ARQ.
 *   A-doze    -> radio sleeps between DTIM beacons   -> waiting is cheap, ARQ
 *                wins everywhere, Claim 1 falls back to Claims 2 and 3.
 *
 * Two frontier models disagree by 5x about which happens. This settles it.
 *
 * HOW THE WAIT IS IMPLEMENTED — differs per chip, deliberately:
 *   ESP32   : BSD socket, recvfrom() with SO_RCVTIMEO = 500 ms. The FreeRTOS
 *             task genuinely blocks; the CPU is off the bus during the wait.
 *   ESP8266 : the Arduino core has NO BSD socket layer (lwIP is built with
 *             LWIP_SOCKET=0 and there is no RTOS task to block) — recvfrom()
 *             does not exist there. Instead: send via WiFiUDP, then delay(500).
 *             On the ESP8266, delay() yields to the WiFi/system task and
 *             permits modem sleep, so it is that platform's honest equivalent
 *             of a blocking wait. What must NEVER be used on either chip is a
 *             busy poll of parsePacket() — that keeps the CPU hot and makes
 *             every arm look like A-listen (see README).
 *
 * WHERE THE PACKET GOES — the GATEWAY, port 9999, by default. An unoccupied
 * "blackhole" address (the old .254 trick) never ARP-resolves, so lwIP quietly
 * queues the datagram and NOTHING is transmitted, while ARP retries add spikes
 * inside the plateau. The gateway always ARP-resolves, so the publish really
 * leaves the radio; its ICMP port-unreachable reply (if any) is ignored by an
 * unconnected UDP socket and does not end the wait.
 *
 * FIVE ARMS. The comparisons that matter are 4-vs-2 and 5-vs-3: does WAITING
 * for a packet cost more than merely being associated and idle?
 *
 *   1  WiFi off                                  (floor)
 *   2  associated, idle, power-save ON           (baseline)
 *   3  associated, idle, power-save OFF          (baseline)
 *   4  send + wait 500 ms, power-save ON         <- key measurement
 *   5  send + wait 500 ms, power-save OFF        <- key measurement
 *
 * SCOPE: marker pin pulses N times to announce arm N, then stays HIGH for the
 * measurement window. Count pulses, then measure mean current over the plateau.
 * Note the plateau includes one short TX burst per 500 ms wait (~8 per window);
 * that mirrors a real QoS-1 publish-and-wait cycle and is part of the cost.
 * ==========================================================================*/

#include <Arduino.h>

/* ---- status LED, per platform -------------------------------------------
 * Unused in this build.  The marker-pulse path announces every arm on the
 * marker GPIO, which a scope reads with USB unplugged, so no LED code is
 * needed to tell the arms apart.  The definitions are kept so that this file
 * stays a mechanical excerpt of the shared source, and because the pin-and-
 * polarity trap described below is worth carrying to anyone who adds one.
 *
 * The two boards differ in BOTH pin and polarity, and the polarity is the trap:
 * the NodeMCU's LED is active LOW while a typical ESP32 devkit's is active
 * HIGH. Writing LOW to "turn on" would therefore mean OPPOSITE things on the
 * two targets, and "steady lit = not associated" would silently invert into
 * "steady lit = running fine" on the ESP32. Hence explicit ON/OFF levels
 * rather than raw HIGH/LOW at the call sites.
 *
 * LED_BUILTIN is not defined at all for board = esp32dev, so it cannot simply
 * be reused. */
#if defined(ESP32)
  #include <WiFi.h>
  #include <esp_wifi.h>
  #include <lwip/sockets.h>
  #include <lwip/netdb.h>
  #define MARKER_PIN 4
  #define STATUS_LED     2        /* onboard LED on most ESP32 devkits */
  #define LED_ON_LEVEL   HIGH     /* active HIGH */
  #define LED_OFF_LEVEL  LOW
#elif defined(ESP8266)
  #include <ESP8266WiFi.h>
  #include <WiFiUdp.h>
  extern "C" {
    #include "user_interface.h"   /* wifi_set_country() — see connect_wifi() */
  }
  #define STATUS_LED     LED_BUILTIN
  #define LED_ON_LEVEL   LOW      /* NodeMCU onboard LED is active LOW */
  #define LED_OFF_LEVEL  HIGH
  #define MARKER_PIN 5          /* D1 on NodeMCU */
#endif

/* ---- EDIT THESE ----------------------------------------------------------
 * Credentials are redacted in the published artifact.  The measurements in
 * ../devices/esp8266/results/ were taken against a 2.4 GHz phone hotspot
 * whose SSID is not published; the AP's DTIM interval is part of the result and must be
 * reported with any re-measurement, since it sets the doze schedule that arm 4
 * is measuring.
 *
 * Supply them WITHOUT editing this file, so the published copy stays clean:
 * create firmware/wifi_credentials.h (git-ignored, see .gitignore) containing
 *
 *     #define WIFI_SSID "My Network"
 *     #define WIFI_PASS "secret"
 *
 * A header is used rather than -D build flags because SSIDs commonly contain
 * spaces, which survive a header verbatim but need fragile shell/SCons quoting
 * as a command-line macro.
 */
#if defined(__has_include)
#  if __has_include("wifi_credentials.h")
#    include "wifi_credentials.h"
#  endif
#endif

#ifndef WIFI_SSID
#define WIFI_SSID "<your-2.4GHz-SSID>"
#endif
#ifndef WIFI_PASS
#define WIFI_PASS "<your-passphrase>"
#endif
static const char *SSID = WIFI_SSID;
static const char *PASS = WIFI_PASS;
/* Destination for the never-answered publish. Leave empty to use the GATEWAY,
 * which is the right choice on almost every network (always ARP-resolves, so
 * the packet genuinely leaves the radio). Only set an explicit IP if you know
 * that host exists at L2 and is silent on the port. */
static const char *BLACKHOLE_IP_OVERRIDE = "";
static const uint16_t BLACKHOLE_PORT = 9999;
/* -------------------------------------------------------------------------- */

#define WAIT_MS     500      /* the ACK timeout under test */
#define WINDOW_MS 10000      /* length of each scope plateau — long enough to study the shape */
#define IDLE_MS    3000      /* gap between plateaus */

static IPAddress blackhole;

static void marker(bool high) { digitalWrite(MARKER_PIN, high ? HIGH : LOW); }

static void announce(uint8_t arm)
{
    for (uint8_t i = 0; i < arm; i++) { marker(true); delay(30); marker(false); delay(30); }
    delay(200);
}

static void set_powersave(bool enabled)
{
#if defined(ESP32)
    esp_wifi_set_ps(enabled ? WIFI_PS_MIN_MODEM : WIFI_PS_NONE);
#elif defined(ESP8266)
    WiFi.setSleepMode(enabled ? WIFI_MODEM_SLEEP : WIFI_NONE_SLEEP);
#endif
    delay(400);            /* let the AP learn the new power-save state */
}

/* ---- platform-specific send-and-wait ------------------------------------
 * THE ONE PLACE THE TWO TARGETS GENUINELY DIVERGE, and the divergence is forced
 * by the platform rather than chosen.  Both implementations must have the same
 * meaning: "the application has published and is now doing nothing until the
 * acknowledgement deadline passes."  What is measured is what the RADIO does
 * during that nothing.
 *
 *   ESP32   — a real BSD socket with SO_RCVTIMEO.  The FreeRTOS task blocks in
 *             recvfrom() and is off the CPU entirely until the timeout expires.
 *
 *   ESP8266 — there is no BSD socket layer to block in.  The Arduino core builds
 *             lwIP with LWIP_SOCKET=0, and there is no RTOS task to suspend, so
 *             recvfrom() does not exist on this platform at all.  The honest
 *             equivalent is WiFiUDP send followed by delay(WAIT_MS): on the
 *             ESP8266 delay() yields to the WiFi/system task, which is exactly
 *             the condition under which modem sleep is permitted to engage.
 *             Anything that does NOT yield would forbid doze and prejudge the
 *             experiment.
 *
 * WHAT MUST NEVER BE USED ON EITHER CHIP: a busy poll of parsePacket().  An
 * earlier revision did that.  A busy poll keeps the CPU hot for the whole wait,
 * so every arm draws near-full current and every arm looks like A-listen —
 * which is the hypothesis under test.  It would have produced a confident
 * confirmation of our own hypothesis out of a measurement artefact.  If you
 * change this code, the test to apply is: does the wait yield?
 * -------------------------------------------------------------------------*/
#if defined(ESP32)

static int sock = -1;

static void open_socket(void)
{
    if (sock >= 0) { close(sock); sock = -1; }
    sock = socket(AF_INET, SOCK_DGRAM, 0);
    if (sock < 0) { Serial.println("socket() FAILED"); return; }
    struct timeval tv;
    tv.tv_sec  = WAIT_MS / 1000;
    tv.tv_usec = (WAIT_MS % 1000) * 1000;
    setsockopt(sock, SOL_SOCKET, SO_RCVTIMEO, &tv, sizeof(tv));
}

/* Send one datagram, then block until the timeout expires with no reply.
   This is exactly an unacknowledged QoS-1 publish. */
static void send_and_block(void)
{
    struct sockaddr_in dst;
    memset(&dst, 0, sizeof(dst));
    dst.sin_family      = AF_INET;
    dst.sin_port        = htons(BLACKHOLE_PORT);
    dst.sin_addr.s_addr = (uint32_t)blackhole;

    const char payload[64] = "frame-test-publish";
    sendto(sock, payload, sizeof(payload), 0, (struct sockaddr *)&dst, sizeof(dst));

    char buf[64];
    struct sockaddr_in src;
    socklen_t slen = sizeof(src);
    (void)recvfrom(sock, buf, sizeof(buf), 0, (struct sockaddr *)&src, &slen);
    /* returns -1 with EAGAIN after WAIT_MS. That wait is what we measure. */
}

#elif defined(ESP8266)

static WiFiUDP udp;

static void open_socket(void) { udp.begin(43333); }

/* No BSD sockets on this core: send, then delay(). delay() yields to the
   system task, so power-save (if enabled) can doze the modem — the honest
   ESP8266 equivalent of a blocking recvfrom. NOT a parsePacket() poll:
   see the long comment above for why a busy poll would fake an A-listen
   result on every arm. */
static void send_and_block(void)
{
    const char payload[64] = "frame-test-publish";
    udp.beginPacket(blackhole, BLACKHOLE_PORT);
    udp.write((const uint8_t *)payload, sizeof(payload));
    udp.endPacket();
    delay(WAIT_MS);
}

#endif

static void connect_wifi(void)
{
    WiFi.mode(WIFI_STA);
#if defined(ESP8266)
    /* WIDEN THE ALLOWED CHANNEL RANGE before scanning or associating.
     *
     * The ESP8266's default region configuration permits channels 1-11 only.
     * In an ETSI region (Turkey included) an AP may legally sit on channel 12
     * or 13, and such a network is INVISIBLE to the default configuration: it
     * is absent from scan results AND WiFi.begin() will not find it. The
     * symptom is indistinguishable from a wrong SSID or a switched-off AP,
     * which is what sent this session chasing the phone's settings.
     *
     * The evidence that made this suspect: every network in every scan sat on
     * channel 1, 4, 6 or 11 -- never above 11 -- which is what a restricted
     * radio looks like, not what a crowded campus band looks like.
     *
     * Setting the range costs nothing when the AP is on 1-11 anyway, so it is
     * applied unconditionally rather than as a fallback. */
    wifi_country_t country = { .cc = "TR", .schan = 1, .nchan = 13,
                               .policy = WIFI_COUNTRY_POLICY_MANUAL };
    wifi_set_country(&country);
#endif
    WiFi.begin(SSID, PASS);
    Serial.print("connecting");
    uint32_t t0 = millis();
    while (WiFi.status() != WL_CONNECTED && millis() - t0 < 20000) { delay(250); Serial.print("."); }
    Serial.println();
    if (WiFi.status() == WL_CONNECTED) {
        if (strlen(BLACKHOLE_IP_OVERRIDE) > 0) blackhole.fromString(BLACKHOLE_IP_OVERRIDE);
        else                                   blackhole = WiFi.gatewayIP();
        Serial.print("connected, IP "); Serial.println(WiFi.localIP());
        Serial.print("blackhole    "); Serial.print(blackhole);
        Serial.print(":");             Serial.println(BLACKHOLE_PORT);
        Serial.print("RSSI         "); Serial.println(WiFi.RSSI());
    } else {
        Serial.println("WIFI FAILED - check SSID/PASS. Arms 2-5 will be meaningless.");
        /* List what IS visible. This separates the two failures that look
         * identical from the outside: the AP is ABSENT (hotspot switched off,
         * or moved to 5 GHz where an ESP8266 physically cannot see it) versus
         * the AP is PRESENT but refusing the credentials. Without this the only
         * evidence is a silent timeout, which says nothing about which. */
        Serial.print("scanning... ");
        int n = WiFi.scanNetworks();
        Serial.print(n); Serial.println(" networks visible (2.4 GHz only):");
        for (int i = 0; i < n; i++) {
            Serial.print("  \"");      Serial.print(WiFi.SSID(i));
            Serial.print("\"  RSSI "); Serial.print(WiFi.RSSI(i));
            Serial.print("  ch ");     Serial.println(WiFi.channel(i));
        }
        Serial.print("looking for : \""); Serial.print(SSID);
        Serial.println("\"  <- must match one above, character for character");
    }
    open_socket();
}

static void run_arm(uint8_t arm)
{
    announce(arm);

    switch (arm) {
        case 1:
            WiFi.mode(WIFI_OFF);
#if defined(ESP8266)
            WiFi.forceSleepBegin();   /* WIFI_OFF alone leaves the RF powered on ESP8266 —
                                         measured 81 mA instead of the true ~15 mA floor */
#endif
            delay(500);
            break;
        case 2: if (WiFi.status() != WL_CONNECTED) connect_wifi(); set_powersave(true);  break;
        case 3: if (WiFi.status() != WL_CONNECTED) connect_wifi(); set_powersave(false); break;
        case 4: if (WiFi.status() != WL_CONNECTED) connect_wifi(); set_powersave(true);  break;
        case 5: if (WiFi.status() != WL_CONNECTED) connect_wifi(); set_powersave(false); break;
    }

    marker(true);
    uint32_t t0 = millis();
    while (millis() - t0 < WINDOW_MS) {
        if (arm <= 3) delay(500);           /* idle in long chunks: ESP8266 modem-sleep
                                               never engaged during 50 ms delays, making
                                               the PS-on baseline read like PS-off */
        else          send_and_block();     /* publish, then wait for nothing    */
    }
    marker(false);

    if (arm == 1) {                          /* restore for the next arm */
#if defined(ESP8266)
        WiFi.forceSleepWake();
        delay(100);
#endif
        connect_wifi();
    }
    delay(IDLE_MS);
}

void setup()
{
    Serial.begin(115200);
    delay(300);
    pinMode(MARKER_PIN, OUTPUT);
    marker(false);

    Serial.println("\n=== WiFi ACK-WAIT ENERGY TEST (Claim 1) ===");
#if defined(ESP32)
    Serial.println("target: ESP32   (wait = blocking recvfrom, SO_RCVTIMEO)");
#elif defined(ESP8266)
    Serial.println("target: ESP8266 (wait = WiFiUDP send + yielding delay)");
#endif
    Serial.print("marker pin  : GPIO "); Serial.println(MARKER_PIN);
    Serial.print("wait under test: ");   Serial.print(WAIT_MS); Serial.println(" ms");
    connect_wifi();

    Serial.println("\nARMS (count the marker pulses):");
    Serial.println("  1  WiFi OFF                          (floor)");
    Serial.println("  2  associated, idle, PS on            (baseline)");
    Serial.println("  3  associated, idle, PS off           (baseline)");
    Serial.println("  4  send + 500ms wait, PS on           <-- key");
    Serial.println("  5  send + 500ms wait, PS off          <-- key");
    Serial.println("\nCompare 4-vs-2 and 5-vs-3: does WAITING cost more than idling?");
    Serial.println("Close this terminal before measuring - USB serial adds current.\n");
}

void loop()
{
    for (uint8_t a = 1; a <= 5; a++) run_arm(a);
}
