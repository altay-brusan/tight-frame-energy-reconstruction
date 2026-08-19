#!/usr/bin/env python3
"""
corpora.py -- the seeded synthetic signal corpus, and nothing else.

Artifact component: code/frame-library/host/.

WHY THIS IS ITS OWN FILE.  Two separate pieces of work draw signals from this
corpus: the decode-free estimator validation of the published paper, and the
deferred retransmission-versus-redundancy crossover study.  It used to live in
experiment_offline.py, which belongs to the second of those and imports its
whole stack -- arq_sim, energy_model, rs_baseline, drop_schedule, framecodec,
wire.  Importing forty lines of signal generation therefore pulled in every
module of a study the current paper does not use.  Splitting it means the
published results depend on the codec and this file, and on nothing from the
crossover work.

It is a move, not a copy: experiment_offline.py imports make_corpus from here,
so there is still exactly one definition and the two studies cannot drift onto
different corpora.  Changing the generator or its default seed changes both.

Input:   nothing.  Every corpus is generated from the seed argument alone.
Output:  an (n_epochs, n) float64 array, unit RMS.
Invoke:  from corpora import make_corpus   (host/ must be on sys.path)

THE SEED IS PART OF THE RESULT.  Default 20260810, and the published runs use
it.  The four families are a DECLARED FACTOR rather than an implementation
detail -- the choice of corpus changes the answer -- which is why each one is
named in the paper and reported separately.
"""
from __future__ import annotations

import numpy as np


def make_corpus(kind: str, n: int, n_epochs: int, seed: int = 20260810) -> np.ndarray:
    """Seeded signal corpus.  The choice of corpus CHANGES THE ANSWER, so it is a
    declared factor (test_plan.md 9.1), not an implementation detail.

    white   i.i.d. Gaussian.  The adversarial case for zero-order hold, and therefore
            the case most favourable to any redundancy scheme.  Do not report only this.
    smooth  low-pass random process (a plausible temperature/humidity trace).  Zero-order
            hold does WELL here, which is exactly why arm D and C-partial must be run on
            it: "just interpolate at the gateway" is a real objection.
    step    piecewise-constant with occasional jumps (an event-driven sensor).
    ar1     first-order autoregressive, rho = 0.9.
    """
    rs = np.random.default_rng(seed)
    if kind == "white":
        X = rs.standard_normal((n_epochs, n))
    elif kind == "smooth":
        X = rs.standard_normal((n_epochs, n + 32))
        k = np.hanning(17)
        k /= k.sum()
        X = np.array([np.convolve(row, k, mode="same")[16:16 + n] for row in X])
    elif kind == "step":
        X = np.zeros((n_epochs, n))
        for e in range(n_epochs):
            v = rs.standard_normal()
            for i in range(n):
                if rs.random() < 0.08:
                    v = rs.standard_normal()
                X[e, i] = v
    elif kind == "ar1":
        X = np.zeros((n_epochs, n))
        for e in range(n_epochs):
            v = rs.standard_normal()
            for i in range(n):
                v = 0.9 * v + np.sqrt(1 - 0.81) * rs.standard_normal()
                X[e, i] = v
    else:
        raise ValueError(f"unknown corpus {kind!r}")
    X = X / np.std(X)                       # unit RMS, so sigma_x = 1 as the model assumes
    return X.astype(np.float64)
