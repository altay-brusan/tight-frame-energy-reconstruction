"""The decode-free estimate on the Paderborn bearing data, across operating
settings: speed, load torque and radial force.

Answers the TIM point R3.8 and the referee point R13 of the draft v22 review:
is the error scale, the fixed-pattern bias and its correction stable when the
operating condition changes? Uses the frame the codec ships, the stride packet
map and the same estimators as equal_bytes_and_correction.py, on recorded
vibration from data/paderborn (fetched by data/paderborn/fetch.py).

Pools. For each health class (healthy: K001, K002; outer race, real damage:
KA04, KA15; inner race, real damage: KI04, KI14) and each of the four
settings, the vibration channel of the recordings is cut into consecutive
non-overlapping 16-sample blocks, at the native 64 kHz and after decimation by
four to 16 kHz (eighth-order Chebyshev anti-alias filter, zero phase), and
N_SIGNALS blocks are taken evenly across the recordings of both bearings.
Each pool is scaled to unit RMS level. Blocks of zero energy are dropped.

Per pool, at every packet count: the RRMS error over all patterns and blocks
and its departure from Eq. (9) of the manuscript; the packet-level scale ratio;
the worst bias at a fixed pattern; the same for the interleaved repetition code;
the pattern-aware correction with Rhat from the even-indexed blocks tested on
the odd-indexed ones; and the energy-weighted level bias. Across pools: Rhat
from the reference setting N15_M07_F10 applied to the other three settings of
the same health class, and Rhat from the healthy class applied to the damaged
classes at the same setting.

Output: results/paderborn_validation.json
"""
from __future__ import annotations

import itertools
import json
import math
import sys
from pathlib import Path

import numpy as np
from scipy.io import loadmat
from scipy.signal import decimate

HERE = Path(__file__).resolve().parent
LIB = HERE.parent.parent / "library"
RAW = HERE.parent.parent / "data" / "paderborn" / "raw"
sys.path.insert(0, str(LIB / "c"))

from frame_table_gen import eqnorm_tight_frame, packet_map     # noqa: E402

n, m, P = 16, 32, 8
g = m // P
A = m / n
N_SIGNALS = 4000
FS = 64000
CLASSES = {"healthy": ["K001", "K002"], "outer_race": ["KA04", "KA15"],
           "inner_race": ["KI04", "KI14"]}
SETTINGS = {"N15_M07_F10": "reference: 1500 rpm, 0.7 Nm, 1000 N",
            "N09_M07_F10": "900 rpm", "N15_M01_F10": "0.1 Nm",
            "N15_M07_F04": "400 N"}
REFERENCE = "N15_M07_F10"
RECORDINGS = 4
RATES = {"64kHz": 1, "16kHz": 4}

F = eqnorm_tight_frame(m, n, 1234).T
PK = [np.asarray(p, dtype=int) for p in packet_map(m, P, "stride")]
G_p = [F[:, p] @ F[:, p].T for p in PK]
assert np.allclose(sum(G_p), A * np.eye(n))
REP_PK = [[p, p + 8, (p + 3) % 8, (p + 3) % 8 + 8] for p in range(P)]
PATTERNS = {k: list(itertools.combinations(range(P), k)) for k in range(1, P + 1)}
M_S = {S: (n / (g * len(S))) * sum(G_p[p] for p in S) for k in range(1, P) for S in PATTERNS[k]}


def law(s):
    return math.sqrt(2 * (n - 1) * (m - s) / ((n + 2) * s * (m - 1)))


C_FRAME = float(sum(np.linalg.norm(Gp, "fro") ** 2 for Gp in G_p))
KAPPA_ISO = (P / A ** 2) * (P * g ** 2 + 2 * C_FRAME) / (n * (n + 2)) - 1


def vibration(path: Path) -> np.ndarray:
    d = loadmat(path, squeeze_me=True, struct_as_record=False)
    key = [k for k in d if not k.startswith("__")][0]
    for ch in np.atleast_1d(d[key].Y):
        if str(ch.Name).lower().startswith("vibration"):
            return np.asarray(ch.Data, dtype=float).ravel()
    raise KeyError(f"no vibration channel in {path.name}")


def pool(cls: str, setting: str, q: int) -> np.ndarray:
    blocks = []
    for b in CLASSES[cls]:
        for i in range(1, RECORDINGS + 1):
            v = vibration(RAW / b / f"{setting}_{b}_{i}.mat")
            v = v - v.mean()
            if q > 1:
                v = decimate(v, q, ftype="iir", zero_phase=True)
            nb = len(v) // n
            blocks.append(v[: nb * n].reshape(nb, n))
    X = np.vstack(blocks).T
    X = X[:, np.sum(X ** 2, axis=0) > 0]
    X = X[:, np.linspace(0, X.shape[1] - 1, N_SIGNALS).round().astype(int)]
    return X / math.sqrt(np.mean(np.sum(X ** 2, axis=0)) / n)


def analyse(X):
    E = np.sum(X ** 2, axis=0)
    Y = F.T @ X
    Tf = np.array([np.sum(Y[p] ** 2, axis=0) for p in PK])
    Tr = np.array([np.sum(X[q] ** 2, axis=0) for q in REP_PK])
    U = X / np.sqrt(E)
    R_tr = U[:, 0::2] @ U[:, 0::2].T / U[:, 0::2].shape[1]
    R_x = (X @ X.T) / np.sum(E)
    out = {"by_k": []}
    for k in range(1, P):
        s = g * k
        ms_f, ms_r, wb_f, wb_r, wb_c, ms_c, ms_u, wl, unb = [], [], 0.0, 0.0, 0.0, [], [], 0.0, 0.0
        acc = np.zeros(X.shape[1])
        for S in PATTERNS[k]:
            rf = (n / s) * Tf[list(S)].sum(axis=0) / E
            rr = (n / s) * Tr[list(S)].sum(axis=0) / E
            acc += rf
            ms_f.append(float(np.mean((rf - 1) ** 2)))
            ms_r.append(float(np.mean((rr - 1) ** 2)))
            wb_f = max(wb_f, abs(float(rf.mean()) - 1))
            wb_r = max(wb_r, abs(float(rr.mean()) - 1))
            M = M_S[S]
            rc = rf[1::2] / float(np.trace(M @ R_tr))
            wb_c = max(wb_c, abs(float(rc.mean()) - 1))
            ms_c.append(float(np.mean((rc - 1) ** 2)))
            ms_u.append(float(np.mean((rf[1::2] - 1) ** 2)))
            wl = max(wl, abs(float(np.trace(M @ R_x)) - 1))
        unb = float(np.max(np.abs(acc / len(PATTERNS[k]) - 1)))
        rrms = math.sqrt(float(np.mean(ms_f)))
        out["by_k"].append({"packets_surviving": k, "frame_rrms": rrms,
                            "departure_from_eq9": rrms / law(s) - 1,
                            "frame_worst_pattern_bias": wb_f,
                            "repetition_rrms": math.sqrt(float(np.mean(ms_r))),
                            "repetition_worst_pattern_bias": wb_r,
                            "corrected_worst_pattern_bias": wb_c,
                            "test_rrms_uncorrected": math.sqrt(float(np.mean(ms_u))),
                            "test_rrms_corrected": math.sqrt(float(np.mean(ms_c))),
                            "level_bias_energy_weighted_worst": wl,
                            "max_block_bias_averaged_over_patterns": unb})
    kap = float(np.mean(P * np.sum(Tf ** 2, axis=0) / (A * E) ** 2 - 1))
    out["kappa_over_isotropic"] = kap / KAPPA_ISO
    out["R_even"] = R_tr
    return out


def transfer(X, R_hat, k=P // 2):
    E = np.sum(X ** 2, axis=0)
    Y = F.T @ X
    Tf = np.array([np.sum(Y[p] ** 2, axis=0) for p in PK])
    s = g * k
    worst = 0.0
    for S in PATTERNS[k]:
        rf = ((n / s) * Tf[list(S)].sum(axis=0) / E)[1::2]
        worst = max(worst, abs(float((rf / float(np.trace(M_S[S] @ R_hat))).mean()) - 1))
    return worst


def main():
    res = {"geometry": {"n": n, "m": m, "P": P, "frame_seed": 1234, "n_signals": N_SIGNALS,
                        "recordings_per_setting_per_bearing": RECORDINGS,
                        "classes": CLASSES, "settings": SETTINGS, "rates": RATES},
           "pools": {}, "transfer": {}}
    pools, R = {}, {}
    for rate, q in RATES.items():
        for cls in CLASSES:
            for st in SETTINGS:
                key = f"{rate}/{cls}/{st}"
                X = pool(cls, st, q)
                pools[key] = X
                a = analyse(X)
                R[key] = a.pop("R_even")
                res["pools"][key] = a
                h = a["by_k"][P // 2 - 1]
                print(f"{key:32s} rrms {h['frame_rrms']:.3f} dep {h['departure_from_eq9']:+.3f} "
                      f"kappa {a['kappa_over_isotropic']:.3f} bias {h['frame_worst_pattern_bias']:.3f} "
                      f"cor {h['corrected_worst_pattern_bias']:.4f} rep {h['repetition_rrms']:.3f}/"
                      f"{h['repetition_worst_pattern_bias']:.3f} lvl {h['level_bias_energy_weighted_worst']:.3f} "
                      f"unb {h['max_block_bias_averaged_over_patterns']:.1e}", flush=True)
        for cls in CLASSES:
            for st in SETTINGS:
                if st == REFERENCE:
                    continue
                key = f"{rate}/{cls}/{st}"
                res["transfer"][f"{key} <- setting {REFERENCE}"] = transfer(pools[key], R[f"{rate}/{cls}/{REFERENCE}"])
        for cls in ("outer_race", "inner_race"):
            for st in SETTINGS:
                key = f"{rate}/{cls}/{st}"
                res["transfer"][f"{key} <- class healthy"] = transfer(pools[key], R[f"{rate}/healthy/{st}"])
    for k, v in res["transfer"].items():
        print(f"transfer {k:60s} {v:.3f}")
    (HERE / "results" / "paderborn_validation.json").write_text(json.dumps(res, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
