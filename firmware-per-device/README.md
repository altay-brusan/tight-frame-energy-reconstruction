# `firmware-per-device/` — one folder, one board, one flash

Seven folders. Pick the one that names your board, read its `README.md`, run
`pio run -t upload` inside it. Nothing else in this repository needs to be open.

Every build here uses the **marker-pulse** method: one binary walks all of that
device's arms in order, announcing each one as *N* short pulses on a GPIO pin
before holding that pin HIGH for the measurement window. Count the pulses on one
scope channel, take the mean current over the plateau on the other. One flash
covers every arm, and because the pin tells you where you are, the measurement
is taken with **USB unplugged** — which matters, because a live USB cable is a
second supply that bypasses the current-measurement path.

| Folder | Board | Arms | Marker pin |
|---|---|---|---|
| `encoder-wb55-cortex-m4f-hardfloat/` | NUCLEO-WB55RG, hardware float | 6 codec phases | PA8 |
| `encoder-wb55-cortex-m4f-softfloat/` | NUCLEO-WB55RG, software float | 6 codec phases | PA8 |
| `encoder-bluepill-cortex-m3/` | Blue Pill STM32F103C8 | 6 codec phases | PA8 |
| `encoder-wb55-cubeide/` | NUCLEO-WB55RG via STM32CubeIDE | 6 codec phases | PA8 |
| `ackwait-nodemcu-esp8266/` | NodeMCU ESP8266 | 5 radio arms | GPIO5 (D1) |
| `ackwait-esp32-devkit/` | ESP32-D0WD-V3 devkit | 5 radio arms | GPIO4 |
| `ackwait-wb55-802154/` | NUCLEO-WB55RG, 802.15.4 | 5 radio arms | *scaffold, unmeasured* |

---

## These folders are generated, and that is the point

A self-contained per-device folder is convenient and, done by hand, dangerous.
On **14 Aug 2026** two builds of the same chip — compared in a draft as
"identical but for the float ABI" — had drifted apart in source, and the
measurement round they produced was void. The rule the repository adopted
afterwards is one source, many targets, and device folders that hold procedure
rather than code.

`generate.py` satisfies both. It copies the shared source, deletes the
`-D FIXED_PHASE` / `-D FIXED_ARM` branches so only the marker-pulse path
survives, and writes a per-device `platformio.ini`. The folders are therefore
standalone to a reader and derived to the repository.

```
py generate.py            regenerate every folder
py generate.py --check    exit 1 if any generated file has drifted
py generate.py --list     print the device table
```

**Never edit anything under a device folder's `src/`.** Every generated file
says so in its first line. Edit the shared source and regenerate:

- `../encoder-energy/firmware/` — `main.cpp`, `codecs.c`, `frame_table.c`
- `../ackwait-energy/firmware/` — `main.cpp`

`--check` is the guard. Run it before believing any comparison drawn across two
of these folders; on the FPU cell in particular, A1 against A2 means nothing
unless the two sources are identical, and `--check` is what proves they are.

The `README.md` inside each device folder **is** hand-written, and `generate.py`
does not touch it. So is everything in `ackwait-wb55-802154/`, which has no
shared source to derive from.

---

## What produced the published numbers

Both shared firmwares carry a second mode, selected at compile time:
`-D FIXED_PHASE=n` on the encoder and `-D FIXED_ARM=n` on the radio. In that
mode one binary runs one arm and nothing else, forever, so the operator reads a
constant off a meter instead of resolving plateaus on a scope.

**Tables III and IV of the manuscript were measured in that mode, not in the
marker-pulse mode these folders build.** The provenance is recorded in
`../encoder-energy/devices/*/results/energy_2026-08-17.txt` and
`../ackwait-energy/devices/*/results/arms_2026-08-17.txt`.

The two modes execute the identical inner loop — same encoder call, same
50-call batch, same buffers on the encoder side; same wait and same idle
chunking on the radio side — which is stated in both sources and is why they
measure the same quantity. But they are not the same run. Numbers you take with
the builds in this directory are your own readings. Record them as such, next to
the supply voltage, the clock and (on the radio legs) the power-save mode.

Each device folder's README quotes the 17 Aug figures as a **sanity target**, so
you can tell a working rig from a broken one, and never as a value to reproduce
to the digit.

---

## The scope setup, common to all of them

Two channels, one shunt:

- **CH1** across a shunt resistor in series with the rail being measured →
  current is `V_shunt / R`. Use the *measured* resistance, not the nominal one.
- **CH2** on the marker pin → tells you which arm you are in.
- Trigger on CH2 rising, timebase long enough to see the whole staircase.
- All grounds meet at the supply's negative terminal.

If the Rigol is not to hand, `../ackwait-energy/devices/wb55-802154/logger-wb55/`
is a WB55 configured as a 12-bit shunt logger that reads the marker line on D2
and prints CSV, 50 ms bins. It is an instrument, not a device under test.
