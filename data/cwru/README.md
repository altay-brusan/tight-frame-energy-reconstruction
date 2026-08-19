# `data/cwru/` — the bearing-vibration recordings

The **recorded** half of the ten signal families. The five synthetic families
are the sibling folders here; see `../README.md` for the whole set and what
the ten together establish.

Ten recordings from the **Case Western Reserve University Bearing Data Center**,
the public benchmark the estimator is validated against in addition to synthetic
signals. They are third-party data, not measurements taken for this study;
everything measured here is under `../../results/encoder-energy/devices/` and
`../../results/ackwait-energy/devices/`.

They are included so the validation runs offline, without a download. If you
would rather not keep third-party data in this tree, delete the `.mat` files —
`../../results/estimator-validation/` ships the result JSONs, so nothing needs re-running to
*read* the numbers, and the table below is enough to fetch them again.

**Source:** <https://engineering.case.edu/bearingdatacenter/download-data-file>
**Accessed:** 16 August 2026
**Cite as:** K. A. Loparo, "Bearing data center seeded fault test data," Case
Western Reserve University, Cleveland, OH, USA. Reference [33] of the paper.

## Scope

The 12 kHz **drive-end** accelerometer set at motor load 0 hp (about 1797 rpm).
One normal baseline plus three fault locations at three fault diameters each.
A 16-sample block at 12 kHz is shorter than one shaft revolution, which is why
these blocks concentrate in a few directions rather than spreading over the
sphere — the property that makes them a real test of a law derived under
isotropy.

| File | Condition | Fault ⌀ | Size | SHA-256 (first 16) |
|---|---|---|---|---|
| `97.mat` | normal baseline | — | 3.9 MB | `16bf48babcf1c7ac` |
| `105.mat` | inner race | 0.007 in | 2.9 MB | `f80b0ea04fd06b37` |
| `169.mat` | inner race | 0.014 in | 2.9 MB | `f5448673725c4ea2` |
| `209.mat` | inner race | 0.021 in | 2.9 MB | `9f723d6d9d2eba71` |
| `118.mat` | ball | 0.007 in | 2.9 MB | `b00628f8dd8d1d93` |
| `185.mat` | ball | 0.014 in | 2.9 MB | `5bea2c60f177215b` |
| `222.mat` | ball | 0.021 in | 2.9 MB | `fcc0ee740fa123b1` |
| `130.mat` | outer race @6 o'clock | 0.007 in | 2.9 MB | `35a095307d097147` |
| `197.mat` | outer race @6 o'clock | 0.014 in | 2.9 MB | `fa571b47cd942f95` |
| `234.mat` | outer race @6 o'clock | 0.021 in | 2.9 MB | `ebcbdb96612e8085` |

## Re-fetching

```bash
for n in 97 105 118 130 169 185 197 209 222 234; do
  curl -L -o "data/cwru/$n.mat" "https://engineering.case.edu/sites/default/files/$n.mat"
done
```

`../../results/estimator-validation/cwru_loader.py` reads them with `scipy.io.loadmat`, picks
the drive-end channel, and groups them into the five conditions the paper
reports: `normal`, `inner_race`, `ball`, `outer_race`, and `all` pooled.
