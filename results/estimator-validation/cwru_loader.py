"""Loader for the Case Western Reserve University bearing vibration benchmark.

Artifact component: results/estimator-validation/.  Imported only by
claim3_parseval_validation.py, and only in `--signals cwru` mode; it is the real
(as opposed to synthetic) signal source for the decode-free estimator validation.

Input:   data/cwru/<id>.mat at the ARTIFACT ROOT -- ten recordings, ~29 MB,
         deliberately kept out of this code tree.  Download URLs below and in
         this folder's README.
Output:  numpy arrays of 16-sample blocks, plus the group labels the
         --family switch selects on.
Invoke:  not run directly; `py -3 claim3_parseval_validation.py --signals cwru
         --family all` pulls it in.  It needs scipy (scipy.io.loadmat).


Scope: the 12 kHz drive-end set at motor load 0 hp (~1797 rpm), which is the
configuration every bearing-diagnosis paper reports.  Ten recordings: one normal
baseline plus inner-race, ball and outer-race (centred, @6 o'clock) defects at
0.007, 0.014 and 0.021 inch.

Files live in  <repo>/data/cwru/<id>.mat  (~29 MB total, NOT in the repo index).
Fetch them with

    curl -L -o data/cwru/97.mat https://engineering.case.edu/sites/default/files/97.mat

and likewise for the other ids in CWRU_FILES below.

Each .mat holds X<id>_DE_time (drive-end accelerometer), X<id>_FE_time (fan end)
and, for the fault files, X<id>_BA_time (base plate).  Only the drive-end channel
is used here, which is the channel the fault signatures are strongest on.

The estimator under test is scale invariant --- Ehat/||x||^2 depends only on the
DIRECTION of the block --- so no per-block normalisation is applied or needed.
A single global scaling to unit RMS is applied so that the quantiser step and the
alarm threshold sit in the same numerical range as the synthetic corpora.
"""
from __future__ import annotations

import pathlib

import numpy as np
import scipy.io

def _artifact_root(start):
    """The directory holding firmware/ and results/.

    That is the repository root -- `repo/` inside the author's project tree,
    the checkout root anywhere else. Located by marker rather than by counting parents, so moving this
    script one level up or down cannot silently redirect every path below.
    """
    for _p in (start, *start.parents):
        if (_p / "firmware").is_dir() and (_p / "results").is_dir():
            return _p
    raise SystemExit("cannot find the artifact root above " + str(start))

def _cwru_dir():
    """Locate data/cwru/.

    The recordings live outside the code tree on purpose, and the two trees put
    them in different places: a standalone checkout keeps data/ at the artifact
    root, while an author tree may keep it alongside. Both are checked, and a
    missing directory is reported as such rather than as an unreadable file.
    """
    root = _artifact_root(pathlib.Path(__file__).resolve().parent)
    for cand in (root / "data" / "cwru", root.parent / "data" / "cwru"):
        if cand.is_dir():
            return cand
    raise SystemExit(
        "data/cwru not found. Looked in:\n  %s\n  %s\n"
        "See data/cwru/README.md for the re-fetch commands."
        % (root / "data" / "cwru", root.parent / "data" / "cwru")
    )


# This used to count parents, which resolved outside the repository entirely in
# a standalone checkout and broke every bearing run there.
DATA = _cwru_dir()

# id, fault group, severity (inch), human label.  All at 12 kHz drive end, 0 hp.
CWRU_FILES = [
    ("97",  "normal",     0.000, "normal baseline"),
    ("105", "inner_race", 0.007, "inner race 0.007in"),
    ("169", "inner_race", 0.014, "inner race 0.014in"),
    ("209", "inner_race", 0.021, "inner race 0.021in"),
    ("118", "ball",       0.007, "ball 0.007in"),
    ("185", "ball",       0.014, "ball 0.014in"),
    ("222", "ball",       0.021, "ball 0.021in"),
    ("130", "outer_race", 0.007, "outer race 0.007in @6"),
    ("197", "outer_race", 0.014, "outer race 0.014in @6"),
    ("234", "outer_race", 0.021, "outer race 0.021in @6"),
]

GROUPS = {
    "all":        [f[0] for f in CWRU_FILES],
    "normal":     ["97"],
    "inner_race": ["105", "169", "209"],
    "ball":       ["118", "185", "222"],
    "outer_race": ["130", "197", "234"],
}


def drive_end(file_id: str) -> np.ndarray:
    """Raw drive-end accelerometer trace for one recording, as a 1-D array."""
    path = DATA / f"{file_id}.mat"
    if not path.exists():
        raise FileNotFoundError(
            f"{path} not found.  Download it with\n"
            f"  curl -L -o {path} "
            f"https://engineering.case.edu/sites/default/files/{file_id}.mat")
    mat = scipy.io.loadmat(str(path))
    key = next(k for k in mat if k.endswith("_DE_time"))
    return np.asarray(mat[key], dtype=np.float64).ravel()


def blocks(file_id: str, n: int = 16, energy_floor_rel: float = 1e-6):
    """Non-overlapping n-sample blocks of one recording, near-zero blocks dropped.

    Returns (X, n_dropped) with X of shape (n, n_blocks): one block per COLUMN,
    matching the convention of the validation script.  A block is dropped when
    its energy is below energy_floor_rel times the median block energy, which
    would make the relative-error ratio numerically meaningless (and, at exactly
    zero, a division by zero).
    """
    sig = drive_end(file_id)
    nb = sig.size // n
    X = sig[:nb * n].reshape(nb, n).T
    e = np.sum(X ** 2, axis=0)
    med = float(np.median(e))
    keep = e > max(energy_floor_rel * med, np.finfo(float).tiny * 1e3)
    return X[:, keep], int((~keep).sum())


def load_group(group: str, n: int = 16, count: int | None = None,
               seed: int = 20260814):
    """Blocks from every recording in `group`, balanced across recordings.

    If `count` is given, that many blocks are returned in total, drawn as an
    evenly-spaced (deterministic, no RNG-stream side effects) decimation of each
    recording's block sequence, so the sample is spread over the whole record
    rather than clustered at its start.  The pool is globally scaled to unit RMS.
    """
    if group not in GROUPS:
        raise ValueError(f"unknown CWRU group {group!r}; pick from {list(GROUPS)}")
    ids = GROUPS[group]
    per = None if count is None else int(np.ceil(count / len(ids)))
    parts, prov, dropped = [], [], 0
    for fid in ids:
        Xf, nd = blocks(fid, n=n)
        dropped += nd
        avail = Xf.shape[1]
        if per is not None and avail > per:
            sel = np.linspace(0, avail - 1, per).round().astype(int)
            Xf = Xf[:, np.unique(sel)]
        parts.append(Xf)
        meta = next(f for f in CWRU_FILES if f[0] == fid)
        prov.append({"file": f"{fid}.mat", "condition": meta[1],
                     "severity_in": meta[2], "label": meta[3],
                     "blocks_available": avail, "blocks_used": Xf.shape[1],
                     "blocks_dropped_zero_energy": nd})
    X = np.hstack(parts)
    if count is not None and X.shape[1] > count:
        sel = np.linspace(0, X.shape[1] - 1, count).round().astype(int)
        X = X[:, np.unique(sel)]
    rms = float(np.sqrt(np.mean(X ** 2)))
    X = X / rms
    info = {"group": group, "sample_rate_hz": 12000, "channel": "drive end",
            "motor_load_hp": 0, "rpm": "1796-1797", "block_len": n,
            "n_blocks": int(X.shape[1]), "global_rms_before_scaling": rms,
            "blocks_dropped_zero_energy": dropped, "recordings": prov}
    return X, info


if __name__ == "__main__":
    for grp in GROUPS:
        X, info = load_group(grp, count=4000)
        print(f"{grp:>11}: {X.shape[1]:>5} blocks from "
              f"{len(info['recordings'])} recording(s), "
              f"dropped {info['blocks_dropped_zero_energy']}")
