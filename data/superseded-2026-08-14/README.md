# `data/superseded-2026-08-14/` — the voided measurement round

> **Nothing here is a result. No number in the paper comes from this folder.**
> Every figure in it was superseded on 17 August 2026 and is retained only so
> that the reason it was voided can be checked against the data that was voided.

This is not a signal family like its sibling folders. It is a bench record, and
it lives under `data/` because it is raw material rather than a finding.

## Why it is kept at all

The live records name these files and explain why they are wrong. Open
`../../results/encoder-energy/devices/wb55-cortex-m4f/results/energy_2026-08-17.txt`
and the fourth line reads:

```
Supersedes:  results_wb55_runB_energy.txt (14 Aug) — VOID, see why below
```

followed by a section headed **WHY 14 AUG WAS VOID**. A claim of that kind is
only checkable if the voided data still exists. Delete these files and the
project's most instructive failure becomes an assertion.

## What went wrong, in each case

**Encoder plane — the wrong pairing.** The 14 August energy table multiplied a
valid power reading by cycle counts taken from a *different build*: the word-XOR
checksum firmware, not the one the power was measured on. Both halves were
individually fine; the product was not. Every ratio derived from it was wrong.
The table also had no phase 6 at all, because the equal-bytes Reed-Solomon
control did not exist yet.

That is the same session in which two builds compared as "identical but for the
float ABI" had drifted apart in source. The standing defence adopted afterwards
is the integer-codec control, and the one-source rule now enforced by
`../../firmware/generate.py --check`.

**Encoder plane — a probe fault.** `results_wb55_runB_energy.txt` also records
an early 7.1 mV plateau through a 1 Ω shunt that was spurious, traced mid-session
to a probe contact fault. After the fix the same plateau read 0.7 mV, and the
99.2 Ω shunt independently gave 0.69 mA. The rule that came out of it — measure
every shunt before use, distrust any reading taken before a discovered fault —
is why the live records quote a *measured* 99.2 Ω rather than a nominal value.

**Radio plane — a superseded method.** The 14 August ESP8266 run used a rotating
firmware, so arm 4 changed before a slowly-averaging supply display could settle
and its mean had to be recorded as "avg ~45 mA" by eye. The 17 August round holds
one arm per binary and reports 40.84 mA. The AP also differed: a phone hotspot
rather than the band-forced Windows hotspot, and the AP's beacon schedule is part
of the result.

## What is here

| | |
|---|---|
| `encoder-energy/` | five text records, WB55 and Blue Pill, 14 Aug |
| `ackwait-energy/results_esp8266_ackwait.txt` | the five-arm table, 14 Aug |
| `ackwait-energy/scope/ackwait_2026*.npz` | six scope captures, ~19 MB, from the rotating-firmware session |

The captures are readable with the same loader as the live ones:

```python
import numpy as np
z = np.load("ackwait-energy/scope/ackwait_20260814_153942.npz")
t, shunt_v = z["t"], z["shunt_v"]
```

Note they predate the per-board naming convention, so they are
`ackwait_<stamp>.npz` rather than `<board>_arm<N>_<stamp>.npz`. That is left as
found: renaming a superseded record to match a convention it never used would
misrepresent it.

## Where the live records are

| Plane | Use this instead |
|---|---|
| Encoder | `../../results/encoder-energy/devices/*/results/{cycles,energy}_2026-08-17.txt` |
| Radio | `../../results/ackwait-energy/devices/*/results/arms_2026-08-17.txt` |

Tables III and IV of the paper come from those, and from nothing here.
