# `esp32-udp-sender/` — the only code that puts frame coefficients on a radio

Rescued from the project's second-generation testbed on 19 Aug 2026, when that
archive was deleted. It is here because `../protocol.md` names it as an existing
asset, and because nothing else in this repository does what it does.

> **Not measured, not maintained, not part of the published paper.** Written
> 13 Aug 2026 for a fire-and-forget UDP testbed. Treat it as a starting point
> for paper 2's node, not as working firmware.

## What it does, and how that differs from everything else here

It encodes a block into `m` tight-frame coefficients on the ESP32 — one
`m x n` float32 matrix-vector product — and sends **each coefficient as its own
6-byte UDP packet**: a `uint16` index and a `float32` value. No acknowledgements,
no retransmission, no protocol. The receiver reconstructs by least squares from
whatever arrives.

Every other piece of firmware in this repository does something else:

| | |
|---|---|
| `../../firmware/shared/encoder-energy/` | encodes, and never transmits — Experiment 1 has no radio at all |
| `../../firmware/shared/ackwait-energy/` | transmits one datagram to a destination that will never answer, and waits — it carries no coefficients |
| **this** | encodes *and* transmits the coefficients |

Paper 2 needs that combination, which is why 114 lines survived the archive.

## Contents

| | |
|---|---|
| `frame_tx_esp32/frame_tx_esp32.ino` | the sender |
| `frame_tx_esp32/frame_data.h` | the frame matrix baked into flash — the ESP32 cannot reproduce numpy's RNG, so the table is generated on the host and compiled in |
| `export_frame_header.py` | generates that header (`--n 16 --redundancy 2 --seed 1234`; 2 KB of flash for 16 to 32) |
| `testbed_instructions.md` | the testbed's own instructions, unedited |

## Before reusing it, read this

Three things about it are **wrong for the current work**, and each is a finding
the measured paper paid for:

1. **One coefficient per packet.** Six bytes of payload under a 28-byte header.
   The published paper's packetisation section exists because of this: bundling
   is what makes the method pay, and the unbundled arrangement is a factor of
   3.35 worse on bytes at the geometry measured. Any paper-2 node must bundle,
   matching `../../firmware/shared/ackwait-energy/`.
2. **Its frame table is its own.** `export_frame_header.py` predates
   `../../library/c/frame_table_gen.py`, which is now the single generator for
   the C table, the Python reference and the firmware's copy. Regenerate from
   that instead, or the node and the gateway will disagree about the frame.
3. **Raw UDP, not MQTT.** Deliberate in the testbed — TCP retransmits and hides
   the effect being measured — but paper 2's arms are defined over MQTT-SN and
   MQTT QoS 0. The transport has to match the arm definitions in `../protocol.md`.

Nothing here has been compiled or run since 13 August 2026.
