"""M2 of the draft v18 round: is the alternating projection better than the
closed-form deterministic frame an implementer would reach for first?

Until now the construction's worth was argued against ONE alternative, sending
every sample twice, which frame_table_gen.py itself calls "the negative control".
That is a straw comparator. This runs the same packet-level quantities on every
equal-norm tight frame the shipped generator can build at this geometry:

  eqnorm        the alternating-projection frame the study ships
  harmonic      the closed-form deterministic frame, "NOT maximally robust at
                these geometries" by the generator's own docstring
  harmonic_rot  harmonic times a seeded random rotation
  gaussian      a random tight frame
  repetition    every sample twice -- the negative control

For each: the best-to-worst spread of the estimator error over the seventy
half-loss patterns, and the worst conditioning of a four-packet sub-frame. Both
are the quantities the manuscript already reports for the shipped frame, so the
contrast is like for like.

Artifact component: results/estimator-validation/.
Input:   library/c/frame_table_gen.py -- the shipped generator, seeded.
Output:  results/frame_family_contrast.json
Invoke:  py -3 frame_family_contrast.py
"""
import itertools
import json
import math
import pathlib
import sys

import numpy as np


def _artifact_root(start):
    for p in (start, *start.parents):
        if (p / "firmware").is_dir() and (p / "results").is_dir():
            return p
    raise SystemExit("cannot find the artifact root above " + str(start))


HERE = pathlib.Path(__file__).resolve().parent
ROOT = _artifact_root(HERE)
sys.path.insert(0, str(ROOT / "library" / "c"))
from frame_table_gen import build_frame                      # noqa: E402

n, m, P, g, SEED = 16, 32, 8, 4, 1234
r = m / n
PKT = [np.arange(j, m, P) for j in range(P)]                 # stride map
HALF = list(itertools.combinations(range(P), 4))             # 70 patterns
assert len(HALF) == 70


def xi(F, idx):
    """Flatness defect of the surviving sub-frame -- the manuscript's own."""
    gram = F[:, idx].T @ F[:, idx]
    return n * float(np.sum(gram * gram)) / float(np.trace(gram)) ** 2


def rrms(x):
    return 100.0 * math.sqrt(max(0.0, 2.0 * (x - 1.0) / (n + 2)))


FAMILIES = ["eqnorm", "harmonic", "harmonic_rot", "gaussian", "repetition"]
out = {"geometry": {"n": n, "m": m, "P": P, "g": g, "seed": SEED,
                    "patterns": len(HALF)},
       "families": {}}

print("%-13s %8s %8s %8s %9s %12s %10s" %
      ("family", "best%", "typ%", "worst%", "spread%", "worst cond", "singular"))
for kind in FAMILIES:
    A = build_frame(kind, m, n, SEED)                        # (m, n)
    F = A.T                                                  # (n, m)
    tight = float(np.linalg.norm(F @ F.T - r * np.eye(n)))
    colspread = float(np.abs(np.linalg.norm(F, axis=0) - 1).max())

    xs, conds, singular = [], [], 0
    for pat in HALF:
        idx = np.concatenate([PKT[j] for j in pat])
        xs.append(xi(F, idx))
        s = np.linalg.svd(F[:, idx], compute_uv=False)
        if s[-1] <= 1e-12 * s[0]:
            singular += 1
            conds.append(float("inf"))
        else:
            conds.append(float(s[0] / s[-1]))
    best, worst = rrms(min(xs)), rrms(max(xs))
    typ = rrms(float(np.mean(xs)))
    finite = [c for c in conds if math.isfinite(c)]
    worst_cond = max(finite) if finite else float("inf")

    out["families"][kind] = {
        "tightness_fro_err": tight, "max_col_norm_dev": colspread,
        "rrms_best_pct": best, "rrms_typical_pct": typ, "rrms_worst_pct": worst,
        "spread_pct_of_typical": 100.0 * (worst - best) / typ,
        "worst_four_packet_cond": worst_cond,
        "singular_four_packet_patterns": singular,
        "maximally_robust_on_packet_map": singular == 0,
    }
    print("%-13s %8.2f %8.2f %8.2f %9.2f %12s %10d" %
          (kind, best, typ, worst, 100.0 * (worst - best) / typ,
           ("%.1f" % worst_cond) if math.isfinite(worst_cond) else "inf",
           singular))

RES = HERE / "results"
RES.mkdir(exist_ok=True)
p = RES / "frame_family_contrast.json"
p.write_text(json.dumps(out, indent=1), encoding="utf-8")
print("\nwrote", p)
