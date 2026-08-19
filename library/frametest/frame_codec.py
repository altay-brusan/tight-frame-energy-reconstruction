"""Frame codec shared by sender and receiver. No dependencies beyond numpy."""
import numpy as np

def make_tight_frame(n, m, seed=1234):
    """n-dim signal -> m coefficients. Same seed on both ends = same frame.
    Tight: F F^T = (m/n) I, so every coefficient carries equal weight."""
    A = np.random.default_rng(seed).normal(size=(n, m))
    U, _, Vt = np.linalg.svd(A, full_matrices=False)
    return U @ Vt * np.sqrt(m / n)

def encode(F, x):
    """Signal (n,) -> coefficients (m,). This is all the sender does."""
    return F.T @ x

def decode(F, idx, vals, n):
    """Reconstruct from SURVIVING coefficients only.
    idx = indices that arrived, vals = their values."""
    if len(idx) < n:
        return None                      # under-determined: cannot recover
    xh, *_ = np.linalg.lstsq(F[:, idx].T, vals, rcond=None)
    return xh
