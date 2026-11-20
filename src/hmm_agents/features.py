"""Prefix features for early failure prediction.

Every feature for prefix length t uses ONLY steps 1..t of the run. HMM features
come from the forward (filtering) recursion, never Viterbi/smoothing.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from .hmm import CategoricalHMM
from .parsing import ACTIONS

BEHAVIOR_FEATURES = [
    "err_count", "err_rate", "err_streak", "repeat_cmds", "n_viewed_files",
    "n_edited_files", "any_test_passed", "first_edit_step", "has_edited",
    *[f"frac_{a}" for a in ACTIONS],
]
CONTEXT_FEATURES = ["log_issue_len"]


def _streak(errors: list[bool]) -> int:
    n = 0
    for e in reversed(errors):
        if not e:
            break
        n += 1
    return n


def behavior_features(row: pd.Series, t: int) -> dict[str, float]:
    acts, errs, cmds = row["actions"][:t], list(row["errors"][:t]), row["commands"][:t]
    edits = [i for i, a in enumerate(acts) if a == "edit"]
    return {
        "err_count": sum(errs),
        "err_rate": sum(errs) / t,
        "err_streak": _streak(errs),
        "repeat_cmds": len(cmds) - len(set(cmds)),
        "n_viewed_files": len({f for f in row["viewed_files"][:t] if f}),
        "n_edited_files": len({f for f in row["edited_files"][:t] if f}),
        # "passed" = a test suite passed OR the agent's script printed a success message
        # (exp01 / dev_docs/02_parser_revamp.md, decision 3).
        "any_test_passed": float(any(row["test_passed"][:t]) or any(row["success_msg"][:t])),
        "first_edit_step": (edits[0] + 1) if edits else t + 1,
        "has_edited": float(bool(edits)),
        **{f"frac_{a}": sum(x == a for x in acts) / t for a in ACTIONS},
        "log_issue_len": np.log1p(row["issue_len"]),
    }


# Behaviour features depend only on a run's first t steps, so they can be cached by
# (run_id, t) (run_id is stable across rebuilds). Call clear_feature_cache() if
# runs with reused run_ids but different content are loaded in one process (tests).
_BEH_CACHE: dict[tuple[int, int], dict[str, float]] = {}


def clear_feature_cache() -> None:
    _BEH_CACHE.clear()


def behavior_table(runs: pd.DataFrame, t: int) -> pd.DataFrame:
    """behavior_features (+ log_issue_len) for every row, cached by (run_id, t)."""
    out = []
    for r in runs.itertuples(index=False):
        key = (int(r.run_id), t)
        if key not in _BEH_CACHE:
            _BEH_CACHE[key] = behavior_features(r._asdict(), t)
        out.append(_BEH_CACHE[key])
    return pd.DataFrame(out, columns=BEHAVIOR_FEATURES + CONTEXT_FEATURES)


def ngram_names() -> list[str]:
    from .parsing import SYMBOLS
    S = len(SYMBOLS)
    return ([f"uni_{SYMBOLS[i]}" for i in range(S)]
            + [f"bi_{SYMBOLS[i]}>{SYMBOLS[j]}" for i in range(S) for j in range(S)])


def ngram_features(symbol_prefixes: list, t: int) -> np.ndarray:
    """Plain sequence summary (the baseline the HMM must beat, checklist item 5):
    unigram frequencies (12) and bigram frequencies (144) of the first t symbols."""
    from .parsing import SYMBOLS
    S = len(SYMBOLS)
    out = np.zeros((len(symbol_prefixes), S + S * S))
    for r, s in enumerate(symbol_prefixes):
        s = np.asarray(s[:t], int)
        out[r, :S] = np.bincount(s, minlength=S) / len(s)
        if len(s) > 1:
            out[r, S:] = np.bincount(s[:-1] * S + s[1:], minlength=S * S) / (len(s) - 1)
    return out


def hmm_features(hmm: CategoricalHMM, sequences: list[np.ndarray], t: int) -> np.ndarray:
    """[P(z_t = k | x_1..t) for k] + [mean log-lik per step of the prefix]."""
    prefixes = [np.asarray(s[:t]) for s in sequences]
    filt = np.stack([f[-1] for f in hmm.filter(prefixes)])
    ll = hmm.score_samples(prefixes) / np.array([len(p) for p in prefixes])
    return np.column_stack([filt, ll])


def hmm_feature_names(K: int) -> list[str]:
    return [f"p_state_{k}" for k in range(K)] + ["prefix_loglik_per_step"]


ENTER_RUN = 3  # "entered state k" = k was the most likely filtered state 3 steps in a row
               # (same rule as the Viterbi trap analysis in dev_docs/05, but causal)


def _longest_run(mask: np.ndarray) -> int:
    best = cur = 0
    for m in mask:
        cur = cur + 1 if m else 0
        best = max(best, cur)
    return best


def history_from_filtered(filt: np.ndarray) -> np.ndarray:
    """Trap-history summary of ONE prefix's filtered posteriors (t x K), all causal:
    occ_k     mean P(z_s = k | x_1..s) over s <= t  (share of time spent in k)
    max_k     max  P(z_s = k | x_1..s) over s <= t  (was k ever likely?)
    entered_k 1 if k was the argmax for >= ENTER_RUN consecutive steps
    cur_dwell consecutive steps (up to t) the current argmax state has held
    switch_rate number of argmax changes / t
    """
    t, K = filt.shape
    am = filt.argmax(1)
    dwell = 1
    while dwell < t and am[t - 1 - dwell] == am[-1]:
        dwell += 1
    entered = [float(_longest_run(am == k) >= ENTER_RUN) for k in range(K)]
    return np.concatenate([filt.mean(0), filt.max(0), entered,
                           [dwell, (am[1:] != am[:-1]).sum() / t]])


def hmm_history_features(filtered: list[np.ndarray], t: int) -> np.ndarray:
    return np.stack([history_from_filtered(f[:t]) for f in filtered])


def hmm_history_names(K: int) -> list[str]:
    return ([f"occ_state_{k}" for k in range(K)] + [f"max_state_{k}" for k in range(K)]
            + [f"entered_state_{k}" for k in range(K)] + ["cur_dwell", "switch_rate"])


def build_prefix_table(df: pd.DataFrame, hmm: CategoricalHMM, t: int) -> pd.DataFrame:
    """Rows = runs still running after t steps (n_steps > t), so the prefix never
    contains the final step (which would leak e.g. an early submit)."""
    alive = df[df["n_steps"] > t].reset_index(drop=True)
    beh = pd.DataFrame([behavior_features(r, t) for _, r in alive.iterrows()])
    prefixes = [np.asarray(s[:t]) for s in alive["symbols"]]
    filtered = hmm.filter(prefixes)
    ll = hmm.score_samples(prefixes) / np.array([len(p) for p in prefixes])
    hm = pd.DataFrame(np.column_stack([np.stack([f[-1] for f in filtered]), ll]),
                      columns=hmm_feature_names(hmm.n_states))
    hist = pd.DataFrame(hmm_history_features(filtered, t),
                        columns=hmm_history_names(hmm.n_states))
    meta = alive[["run_id", "instance_id", "model_name", "target", "n_steps", "split"]]
    return pd.concat([meta, beh, hm, hist], axis=1)


def normalize_within_model(train: pd.DataFrame, others: list[pd.DataFrame],
                           cols: list[str]) -> list[pd.DataFrame]:
    """z-score each feature using the acting model's mean/std from `train`, so the
    value says how unusual the behavior is *for that model*. Unseen models fall
    back to global statistics."""
    g_mu, g_sd = train[cols].mean(), train[cols].std().replace(0, 1).fillna(1)
    stats = train.groupby("model_name")[cols].agg(["mean", "std"])
    out = []
    for frame in [train, *others]:
        frame = frame.copy()
        frame[cols] = frame[cols].astype(float)
        for model, idx in frame.groupby("model_name").groups.items():
            if model in stats.index:
                mu = stats.loc[model].xs("mean", level=1)
                sd = stats.loc[model].xs("std", level=1).replace(0, 1).fillna(1)
            else:
                mu, sd = g_mu, g_sd
            frame.loc[idx, cols] = ((frame.loc[idx, cols] - mu) / sd).to_numpy()
        out.append(frame)
    return out
