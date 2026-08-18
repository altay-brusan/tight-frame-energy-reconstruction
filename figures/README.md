# `figures/` — the paper's figure renderers

Three scripts that draw figures for the manuscript. **They compute nothing.**
Every number they place on a page comes from a measurement or a validation run
that lives elsewhere in `code/`, and that separation is the point: a figure
script that recomputes its own data can drift away from the result it claims to
depict.

| Script | Renders | Reads |
|---|---|---|
| `make_fig1_system.py` | `paper/v4_figures/F1_system.png` (Fig. 1, system diagram) | nothing — hand-laid diagram |
| `make_v8_figures.py` | `paper/v8_figures/{frame_matrix, subframe_erasure, packetisation, survival, error_vs_survivors}.png` (Figs. 2–4) | `../estimator-validation/results/claim3_parseval_results.json` and the shipped frame via `../frame-library/c/frame_table_gen.py` |
| `make_graphical_abstract.py` | `paper/v8_figures/graphical_abstract.png` and `..._300dpi.png` (mandatory for IEEE Sensors) | nothing programmatically — see the caveat below |

Two more figures are rendered by the scripts that produce their data, because
they are those experiments' own figures rather than paper diagrams:

- `../estimator-validation/claim3_parseval_validation.py` → `paper/v4_figures/F6_parseval.png`
- `../estimator-validation/make_family_figure.py` → `paper/v8_figures/error_vs_survivors_families.png`

---

## Running them

```
py -3 make_fig1_system.py
py -3 make_v8_figures.py
py -3 make_graphical_abstract.py
```

They can be run from any directory: every output path is derived from the
script's own location, not from the working directory.

`make_v8_figures.py` needs `../estimator-validation/results/claim3_parseval_results.json`
to exist. If it does not, run
`py -3 ../estimator-validation/claim3_parseval_validation.py` first.

## Where the output goes, and why it goes there

All of them write into **`paper/v4_figures/` and `paper/v8_figures/`** at the
repository root — not into this folder. `paper/build_v8.py` assembles the
manuscript by looking up each figure number in a `FIGMAP` table pointing at those
two directories, so that is where a figure has to land to appear in the paper.
Rebuild the manuscript afterwards with `py -3 paper/build_v8.py`.

## The one thing to keep in step by hand

`make_graphical_abstract.py` carries two measured figures as literal strings:

```
"encoding a block:  0.37 – 12.5 µJ"
"one avoided ACK wait:  42 – 195 mJ"
```

They come from `../encoder-energy/devices/*/results/*runB_energy.txt` and
`../ackwait-energy/devices/esp8266/results/results_esp8266_ackwait.txt`
respectively. Nothing enforces the correspondence, so if either experiment is
re-measured, edit those strings. (The encoder figure in particular is due to
change: the Blue Pill arm is awaiting a re-run with the corrected firmware.)

## Palette

The categorical colour choices in `make_v8_figures.py` and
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
