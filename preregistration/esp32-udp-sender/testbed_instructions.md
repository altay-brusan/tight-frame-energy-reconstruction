# ESP32 sender — the embedded end of the testbed

This is Level 3 of the plan in `../frametest/README.md`, on real hardware: the
ESP32 encodes each signal into m tight-frame coefficients (one m×n float32
matrix–vector product) and fires each coefficient as its own 6-byte UDP packet
over real WiFi. No ACKs, no retransmission, no protocol.

## Steps

1. **Generate the frame header** (the ESP32 can't reproduce numpy's RNG, so the
   encoder matrix is baked into flash):

   ```
   py -3 export_frame_header.py --n 16 --redundancy 2 --seed 1234
   ```

   This writes `frame_tx_esp32/frame_data.h` (2 KB flash for 16→32).

2. **Configure** `frame_tx_esp32/frame_tx_esp32.ino`: WiFi SSID/password and
   `RX_HOST` (the laptop's IP). Flash with Arduino IDE or arduino-cli
   (board: any ESP32 dev module).

3. **Start the receiver** on the laptop (same n/redundancy/seed!):

   ```
   py -3 ../frametest/frame_rx_esp.py --n 16 --redundancy 2
   ```

4. **Reset the ESP32.** The experiment runs once at boot; Serial monitor at
   115200 shows progress and total bytes/time.

Ground truth is not transmitted: signal k is the deterministic
`sin(linspace(0,6,n) + 0.1k)` on both ends, so the receiver can score
reconstruction error without a side channel.

## Experiments this enables

- **Real WiFi loss** at distance / through walls / with interference — no
  netem needed, the radio supplies the loss. Sweep redundancy 1 / 1.5 / 2 / 3.
- **The energy crossover** (the actual research contribution): power the ESP32
  through an INA219/INA226 on the supply rail and compare joules per delivered
  signal against (a) an ARQ variant that retransmits, radio in listen mode
  between sends, and (b) Reed–Solomon fire-and-forget. The frame sender's
  radio-on time is one burst with no listening window — that is the term to
  measure, not just bytes.
- **Bursty loss** — walk out of range mid-run: bursts take out contiguous
  coefficient indices, the known hard case; interleaving is the mitigation.

## Notes

- The ESP32 encodes in float32 end to end, so "exact" recovery is scored as
  relative error < 1e-4 (vs 1e-5 in the laptop-only test) — flash stores F as
  float32 and `sinf`/float accumulation differ from numpy's float64 in the
  seventh digit.
- Encoder cost at n=16, m=32: 512 multiply–accumulates ≈ microseconds on the
  240 MHz LX6; the radio, not the math, is the entire cost. This is the
  embedded-feasibility point for the paper.
