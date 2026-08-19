# NUCLEO-WB55RG, **software float** — build A2

The same board, the same clock, the same `-O2`, the same source as
`../encoder-wb55-cortex-m4f-hardfloat/`. **One thing differs: the
floating-point ABI.**

```
build_flags   = -O2 -mfloat-abi=soft
build_unflags = -mfloat-abi=hard -mfpu=fpv4-sp-d16
```

That is the entire difference, and it is why this folder exists separately.
Isolating the FPU on identical silicon is what lets the paper attribute a factor
to the *part* rather than to the codec — and it is why the pre-registered
question, *does removing the FPU invert the ranking of the float frame encoder
against Reed–Solomon?*, has an answer at all. It does invert: 0.61× with the
FPU, 6.62× without.

Wiring, marker pin, shunt, phases and procedure are **identical** to the
hard-float folder. Read
`../encoder-wb55-cortex-m4f-hardfloat/README.md` sections 2 and 3; only the
build line and the expected numbers differ.

---

## 1. Build

```
pio run -t upload -t monitor
```

Same pinned ST-Link serial as the hard-float build. A quick way to confirm you
flashed the right one: the boot banner prints

```
FPU                : NONE - software float emulation
```

where the hard-float build prints `HARDWARE (-mfloat-abi=hard)`. The linked
image is also visibly larger here (about 31.2 kB against 29.1 kB) because the
soft-float runtime is pulled in.

---

## 2. Sanity targets, not values to reproduce

From `../../../results/encoder-energy/devices/wb55-cortex-m4f/results/`, 17 Aug 2026, at
**32 MHz**, shunt 99.2 Ω, V_MCU 3.25 V. Taken in fixed-phase mode — see
`../README.md`.

| Phase | cycles/call | plateau (mV) | energy (µJ) |
|---|---|---|---|
| 1 idle | — | 68.3 | — |
| 2 `frame_f32` | 52 462 | 68.5 | 3.6792 |
| 3 `frame_q15` | 5 141 | 69.1 | 0.3637 |
| 4 `rs_8_4` | 7 959 | 68.2 | 0.5557 |
| 5 `repeat` | 421 | 68.5 | 0.0295 |
| 6 `rs_8_4_32b` | 4 023 | 68.2 | 0.2809 |

---

## 3. The control, which is the whole point

**Phases 3, 4, 5 and 6 must match the hard-float build to the digit.** They
contain no floating-point instruction, so changing the ABI cannot change what
they execute. Above they agree to ±2 cycles and ≤0.1 mV.

If they do not agree, the two builds differ by something other than the ABI, and
every ratio drawn between them is void. That is not hypothetical: it happened on
14 Aug 2026 and cost a published FPU comparison. Run

```
py ../generate.py --check
```

first — it proves the two sources are identical — and then check the integer
codecs. Report the control alongside the result; it is the evidence that the
cell measured what it claims.

Note the mechanism the pair reveals. `frame_f32` costs 10.9× the energy in
software float, and it is **time, not power**: the plateau is within the 0.2 mA
noise floor of the hard-float one, while the cycle count rises 11.1×.
