"""Comparing HMM fits by their states: distinctness checks and matching across fits.

Ported from the parallel_dev line (`archive/parallel_dev/scripts/03b_compare_k.py`,
dev_docs/16), where K = 14 was chosen as the largest K whose modes are all used and all
distinct. State ids are arbitrary (every refit permutes them), so everything here
compares states by WHAT THEY EMIT and HOW STICKY THEY ARE, never by their numbers.

    distinctness(hmm, seqs)   rare modes (< 1% of Viterbi steps), near-duplicate pairs
                              (emission Hellinger < 0.15 AND stay probabilities within
                              0.10), the closest pair, and the number of sticky states
    match_states(A, B)        one-to-one matching of two fits' states (Hungarian
                              assignment); cost = emission Hellinger + |stay difference|
    common_symbols(B, n)      emission rows restricted to the first n symbol ids, so a
                              12-symbol fit can be compared with a 10-symbol one (the
                              `idle` symbols 10, 11 were appended last; ids 0-9 agree)
"""
from __future__ import annotations

from typing import Sequence

import numpy as np
from scipy.optimize import linear_sum_assignment

RARE = 0.01       # a mode with < 1% of Viterbi steps is rare
DUP_EMIT = 0.15   # emission Hellinger below this ...
DUP_STAY = 0.10   # ... and stay probabilities this close = near-duplicate pair
STICKY = 0.90     # stay probability of a "sticky loop" (parallel_dev, docs/hmm_modes.md)


def hellinger(P: np.ndarray, Q: np.ndarray) -> np.ndarray:
    """Pairwise Hellinger distances between the rows of P and Q (0 = identical, 1 =
    disjoint support). Returns a len(P) x len(Q) matrix."""
    P, Q = np.atleast_2d(P), np.atleast_2d(Q)
    if P.shape[1] != Q.shape[1]:
        raise ValueError(f"different symbol counts: {P.shape[1]} vs {Q.shape[1]}")
    return np.sqrt(0.5 * ((np.sqrt(P)[:, None] - np.sqrt(Q)[None]) ** 2).sum(-1))


def common_symbols(B: np.ndarray, n_symbols: int) -> tuple[np.ndarray, np.ndarray]:
    """(emission rows over symbol ids 0..n_symbols-1, renormalised; probability mass each
    state puts on the dropped symbols)."""
    kept = B[:, :n_symbols]
    mass = kept.sum(1)
    if (mass <= 0).any():
        raise ValueError("a state emits only dropped symbols; it has no common-symbol row")
    return kept / mass[:, None], 1.0 - mass


def match_states(trans_ref: np.ndarray, B_ref: np.ndarray, trans: np.ndarray,
                 B: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Match the states of fit 2 (trans, B) to those of fit 1 (trans_ref, B_ref).

    Cost of a pair = emission Hellinger + |stay probability difference|. Stickiness is in
    the cost because two states can emit alike and differ only in how long they last
    (e.g. hit-or-miss searching vs stuck searching). If the fits have different symbol
    counts, emissions are compared on the common symbol ids.

    Returns (ref_idx, idx, emission_hellinger, stay_diff) for each matched pair; with
    different K, only min(K_ref, K) pairs are matched."""
    n = min(B_ref.shape[1], B.shape[1])
    if B_ref.shape[1] != n:
        B_ref = common_symbols(B_ref, n)[0]
    if B.shape[1] != n:
        B = common_symbols(B, n)[0]
    H = hellinger(B_ref, B)
    S = np.abs(np.diag(trans_ref)[:, None] - np.diag(trans)[None])
    r, c = linear_sum_assignment(H + S)
    return r, c, H[r, c], S[r, c]


def state_shares(hmm, sequences: Sequence[np.ndarray]) -> np.ndarray:
    """Share of all steps that Viterbi assigns to each state."""
    paths = hmm.viterbi([np.asarray(s) for s in sequences])
    return np.bincount(np.concatenate(paths), minlength=hmm.n_states) / sum(map(len, paths))


def run_occupancy(hmm, sequences: Sequence[np.ndarray]) -> np.ndarray:
    """(N, K): share of each run's steps that Viterbi assigns to each state (the
    failed / solved columns of docs/hmm_modes.md average these over runs)."""
    paths = hmm.viterbi([np.asarray(s) for s in sequences])
    return np.stack([np.bincount(p, minlength=hmm.n_states) / len(p) for p in paths])


def distinctness(hmm, sequences: Sequence[np.ndarray], rare: float = RARE,
                 dup_emit: float = DUP_EMIT, dup_stay: float = DUP_STAY,
                 sticky: float = STICKY) -> dict:
    """parallel_dev's K-selection checks: are all modes used, and all different?"""
    share = state_shares(hmm, sequences)
    A, B = hmm.transmat_, hmm.emissionprob_
    stay = np.diag(A)
    H = hellinger(B, B)
    K = len(share)
    pairs = [(H[i, j], abs(stay[i] - stay[j]), i, j) for i in range(K) for j in range(i + 1, K)]
    dups = [p for p in pairs if p[0] < dup_emit and p[1] < dup_stay]
    h, d, i, j = min(pairs) if pairs else (np.nan, np.nan, -1, -1)
    return {"K": K, "n_rare_modes": int((share < rare).sum()),
            "smallest_mode_share": float(share.min()),
            "n_near_duplicate_pairs": len(dups), "closest_pair": f"S{i}-S{j}",
            "closest_hellinger": float(h), "closest_stay_diff": float(d),
            "n_sticky": int((stay >= sticky).sum())}
