// ESP32 frame-coefficient sender. Wire-compatible with frametest/frame_rx_esp.py:
// every packet is 6 bytes big-endian (uint16 index + float32 value), signals are
// delimited by 4-byte markers (0xFFFF, k) and closed by (0xFFFF, 0xFFFE).
//
// 1. python ../export_frame_header.py --n 16 --redundancy 2   -> frame_data.h
// 2. fill in WIFI_* and RX_HOST below
// 3. on the laptop: python frame_rx_esp.py --n 16 --redundancy 2
// 4. flash; the experiment runs once at boot, progress on Serial @115200
#include <WiFi.h>
#include <WiFiUdp.h>
#include "frame_data.h"

const char*    WIFI_SSID   = "your-ssid";
const char*    WIFI_PASS   = "your-password";
const char*    RX_HOST     = "192.168.1.100";  // machine running frame_rx_esp.py
const uint16_t RX_PORT     = 9999;
const int      NUM_SIGNALS = 200;
const float    LOSS        = 0.0f;  // artificial drop rate; keep 0 to measure real WiFi loss
const uint32_t GAP_MS      = 4;

WiFiUDP udp;

uint32_t rngState = 0xC0FFEE;
float frand() {  // xorshift32 -> [0,1), only used for artificial LOSS
  rngState ^= rngState << 13; rngState ^= rngState >> 17; rngState ^= rngState << 5;
  return (rngState >> 8) * (1.0f / 16777216.0f);
}

void sendCoeff(uint16_t idx, float v) {
  uint32_t bits; memcpy(&bits, &v, 4);
  uint8_t buf[6] = { (uint8_t)(idx >> 8), (uint8_t)idx,
                     (uint8_t)(bits >> 24), (uint8_t)(bits >> 16),
                     (uint8_t)(bits >> 8),  (uint8_t)bits };
  udp.beginPacket(RX_HOST, RX_PORT); udp.write(buf, 6); udp.endPacket();
}

void sendMarker(uint16_t k) {
  uint8_t buf[4] = { 0xFF, 0xFF, (uint8_t)(k >> 8), (uint8_t)k };
  udp.beginPacket(RX_HOST, RX_PORT); udp.write(buf, 4); udp.endPacket();
}

void setup() {
  Serial.begin(115200);
  WiFi.begin(WIFI_SSID, WIFI_PASS);
  while (WiFi.status() != WL_CONNECTED) { delay(250); Serial.print("."); }
  Serial.printf("\nWiFi up, IP %s -> %s:%u\n", WiFi.localIP().toString().c_str(), RX_HOST, RX_PORT);
  Serial.printf("TX: n=%d -> m=%d coeffs/signal, %d signals, artificial loss %.0f%%\n",
                FRAME_N, FRAME_M, NUM_SIGNALS, LOSS * 100);

  long sent = 0;
  uint32_t t0 = millis();
  for (int k = 0; k < NUM_SIGNALS; k++) {
    // deterministic test signal — frame_rx_esp.py regenerates the same one to score
    float x[FRAME_N];
    for (int i = 0; i < FRAME_N; i++)
      x[i] = sinf(6.0f * i / (FRAME_N - 1) + 0.1f * k);

    sendMarker(k);
    for (int i = 0; i < FRAME_M; i++) {
      float y = 0;
      for (int j = 0; j < FRAME_N; j++) y += FRAME_FT[i][j] * x[j];
      if (frand() < LOSS) continue;
      sendCoeff(i, y);
      sent++;
    }
    delay(GAP_MS);
  }
  sendMarker(0xFFFE);
  Serial.printf("TX done in %lu ms. %ld packets sent (%ld bytes payload).\n",
                millis() - t0, sent, sent * 6);
}

void loop() {}
