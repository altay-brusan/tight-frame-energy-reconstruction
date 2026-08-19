# `figures/` — the paper's figure renderers

Six scripts that draw figures for the manuscript. **They compute nothing.**
Every number they place on a page comes from a measurement or a validation run
that lives elsewhere in this artifact, and that separation is the point: a
figure script that recomputes its own data can drift away from the result it
claims to depict.

| Script | Renders | Figure | Reads |
|---|---|---|---|
| `make_fig1_conventional.py` | `F1_conventional.png` | Fig. 1 | nothing — hand-laid diagram |
| `make_fig2_system.py` | `F2_system.png` | Fig. 2 | nothing — hand-laid diagram |
| `make_frame_figures.py` | `frame_matrix.png`, `subframe_erasure.png`, `packetisation.png`, `error_vs_survivors.png`, `survival.png` | Figs. 3–5 | `../estimator-validation/results/claim3_parseval_results.json`, and the shipped frame via `../library/c/frame_table_gen.py` |
| `make_fig7_encoder_energy.py` | `F7_encoder_energy.png` | Fig. 7 | `../../results/encoder-energy/devices/*/results/energy_2026-08-17.txt` |
| `make_fig8_ackwait_arms.py` | `F8_ackwait_arms.png` | Fig. 8 | `../../results/ackwait-energy/devices/*/results/arms_2026-08-17.txt` |
| `make_graphical_abstract.py` | `graphical_abstract.png`, `graphical_abstract_300dpi.png` | — | nothing programmatically — see the caveat below |

Two more figures are rendered by the scripts that produce their data, because
they are those experiments' own figures rather than paper diagrams:

- `../estimator-validation/make_family_figure.py` → `error_vs_survivors_families.png`, **Fig. 6**
- `../estimator-validation/claim3_parseval_validation.py` → `parseval_validation.png`, not a
  manuscript figure — it is the validation run's own diagnostic plot

`survival.png` is rendered by `make_frame_figures.py` and is likewise not a
manuscript figure; it is kept because it is the clearest single picture of what
the estimator does as survivors fall away.

**A figure's file name carries its manuscript number, and the two must agree.**
They did not once: Fig. 1 was inserted ahead of the system diagram, every later
figure shifted by one, and three files kept their old numbers for four drafts
while the builder quietly went on finding them. If a figure is renumbered,
rename its file, its script, and its `FIGMAP` entry in the same commit.

---

## Running them

```
py -3 make_fig1_conventional.py
py -3 make_fig2_system.py
py -3 make_frame_figures.py
py -3 make_fig7_encoder_energy.py
py -3 make_fig8_ackwait_arms.py
py -3 make_graphical_abstract.py
```

They can be run from any directory: every output path is derived from the
script's own location, not from the working directory.

`make_frame_figures.py` needs `../estimator-validation/results/claim3_parseval_results.json`
to exist. If it does not, run
`py -3 ../estimator-validation/claim3_parseval_validation.py` first.

## Where the output goes, and why it goes there

In the author's tree the manuscript sits beside this artifact, and every script
writes into **`paper/v4_figures/` or `paper/v8_figures/`** there. `build_ieee.py`
assembles the manuscript by looking each figure number up in a `FIGMAP` table
pointing at those two directories, so that is where a figure has to land to
appear in the paper.

**In a standalone checkout of this repository there is no such manuscript
directory.** Each script detects that — it checks whether a `paper/` directory
exists beside the repository root, or wherever `TIGHT_FRAME_PAPER` points — and
writes to `../figures-out/` instead, so the scripts run to completion from a
clean clone and drop nothing outside the tree.

> The probe used to look for `paper/build_v8.py` specifically. That file was a
> stale duplicate of `../build/build_ieee.py` and was deleted on 19 Aug 2026,
> which silently redirected every figure into `figures-out/` while the paper
> tree kept its old copies. Keying on an unrelated script was the mistake; the
> probe now asks whether the destination is there.

## The one thing to keep in step by hand

`make_graphical_abstract.py` carries two measured figures as literal strings:

```
"encoding a block:  0.37 – 12.5 µJ"
"one avoided ACK wait:  42 – 195 mJ"
```

They come from the 17 Aug measurement round, in
`../../results/encoder-energy/devices/*/results/energy_2026-08-17.txt` and
`../../results/ackwait-energy/devices/*/results/arms_2026-08-17.txt`. Nothing enforces the
correspondence, so if either experiment is re-measured, edit those strings.

## Palette

The categorical colour choices in `make_frame_figures.py` and
`../estimator-validation/make_family_figure.py` were checked with a
colour-vision-deficiency validator, and the rejections are recorded in the
scripts' own headers — the v8 file's green would have failed tritan separation
at ΔE 6.9, so the family figure uses blue/amber instead (ΔE 30.1 protan, 25.0
tritan). Group identity is additionally carried by marker shape, erasure by
hatch plus a strike glyph, and every row of the family residual panel is
directly labelled, so nothing in these figures depends on hue alone.

## Requirements

`matplotlib` and `numpy`. Python is `py -3` on this machine. See
[`../README.md`](../README.md).
