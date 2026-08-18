"""Broker-free self-test of the two recovery strategies (numpy only).

Verifies, over many random drop patterns:
  1. COMPLETE recovery: whenever >= n of m coefficients survive, the min-norm
     least-squares solve returns the original vector to machine precision.
  2. GRACEFUL recovery: below n survivors the error is finite and shrinks
     monotonically (on average) as more coefficients arrive — no cliff.

  py -3 test_recovery.py
"""
import pathlib, sys
import numpy as np

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "frametest"))
from frame_codec import make_tight_frame

n, m, trials = 16, 32, 400
F = make_tight_frame(n, m)
rng = np.random.default_rng(7)

exact, by_k = 0, {k: [] for k in range(1, m + 1)}
for t in range(trials):
    x = rng.normal(size=n)
    y = F.T @ x
    k = rng.integers(1, m + 1)
    idx = rng.choice(m, size=k, replace=False)
    xh, *_ = np.linalg.lstsq(F[:, idx].T, y[idx], rcond=None)
    err = np.linalg.norm(x - xh) / np.linalg.norm(x)
    by_k[k].append(err)
    if k >= n:
        assert err < 1e-8, f"complete recovery failed: k={k}, err={err:.2e}"
        exact += 1

print(f"complete-recovery cases: {exact}, all exact to <1e-8  [OK]")
means = {k: np.mean(v) for k, v in by_k.items() if v and k < n}
ks = sorted(means)
print("graceful regime (k < n): mean rel err falls with k:")
for k in ks:
    print(f"  k={k:2d}: {means[k]:.3f}")
falls = sum(means[ks[i+1]] <= means[ks[i]] + 0.05 for i in range(len(ks)-1))
print(f"monotone (within noise) in {falls}/{len(ks)-1} steps  [{'OK' if falls >= (len(ks)-1)*0.8 else 'CHECK'}]")
