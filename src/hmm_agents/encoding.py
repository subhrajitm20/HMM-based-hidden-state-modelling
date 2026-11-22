"""Shared per-step numeric encoding for sequence models (GRU, SLDS, Kalman-type, ...).

Every continuous-state or neural model should consume the SAME step representation, so
that differences between models come from the model, not from private feature choices.
See dev_docs/11 for the design and for how continuous-state models should treat these
(mostly binary) observations.

Each step i of a run becomes a vector x_i built ONLY from steps 1..i (causal):

    sym_<symbol>      one-hot of the 12 action x ok/err symbols            (12)
    no_match          the step was an empty search                          (1)
    success_msg       a script printed a success message                    (1)
    test_passed       a test suite passed                                   (1)
    repeat_cmd        exact command already issued earlier in the run       (1)
    new_view          viewed a file not viewed before (0 if none viewed)    (1)
    new_edit          edited a file not edited before (0 if none edited)    (1)
    log_pos           log(1 + i), i = 1-based step index                    (1)

D = 19. All but log_pos are 0/1.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from .parsing import SYMBOLS

ENCODER_VERSION = 1
STEP_FEATURE_NAMES = ([f"sym_{s}" for s in SYMBOLS]
                      + ["no_match", "success_msg", "test_passed", "repeat_cmd",
                         "new_view", "new_edit", "log_pos"])
D = len(STEP_FEATURE_NAMES)


def encode_run(row, t: int | None = None) -> np.ndarray:
    """(T x D) float32 array for one run (a prefix_view row, a dict, or a runs row).
    T = min(t, length) if t is given."""
    syms = np.asarray(row["symbols"], int)
    T = len(syms) if t is None else min(t, len(syms))
    x = np.zeros((T, D), np.float32)
    x[np.arange(T), syms[:T]] = 1.0
    S = len(SYMBOLS)
    x[:, S] = np.asarray(row["no_match"][:T], np.float32)
    x[:, S + 1] = np.asarray(row["success_msg"][:T], np.float32)
    x[:, S + 2] = np.asarray(row["test_passed"][:T], np.float32)
    seen_cmd, seen_view, seen_edit = set(), set(), set()
    cmds, views, edits = row["commands"], row["viewed_files"], row["edited_files"]
    for i in range(T):
        c, v, e = cmds[i], views[i], edits[i]
        x[i, S + 3] = c in seen_cmd
        x[i, S + 4] = bool(v) and v not in seen_view
        x[i, S + 5] = bool(e) and e not in seen_edit
        seen_cmd.add(c)
        if v:
            seen_view.add(v)
        if e:
            seen_edit.add(e)
    x[:, S + 6] = np.log1p(np.arange(1, T + 1))
    return x


def encode_prefixes(prefix_runs: pd.DataFrame) -> list[np.ndarray]:
    """Encode every row of prefix_view(runs, t) (already cut to t steps)."""
    return [encode_run(r) for r in prefix_runs.to_dict("records")]


def pad_batch(seqs: list[np.ndarray], max_len: int | None = None
              ) -> tuple[np.ndarray, np.ndarray]:
    """Right-pad to (N, T, D) with a boolean mask (N, T). Long sequences keep their LAST
    max_len steps (the most recent behaviour), if max_len is given."""
    if max_len is not None:
        seqs = [s[-max_len:] for s in seqs]
    T = max((len(s) for s in seqs), default=0)
    X = np.zeros((len(seqs), T, D), np.float32)
    mask = np.zeros((len(seqs), T), bool)
    for i, s in enumerate(seqs):
        X[i, : len(s)] = s
        mask[i, : len(s)] = True
    return X, mask


# ---------------------------------------------------------------------------
# Rich alphabet for HMMs (checklist 17b): symbol x 3 step flags -> 12 * 8 = 96 symbols
# ---------------------------------------------------------------------------

RICH_FLAGS = ["repeat_cmd", "new_file", "passed"]
N_RICH = len(SYMBOLS) * 2 ** len(RICH_FLAGS)


def rich_symbols(row, t: int | None = None) -> np.ndarray:
    """symbol * 8 + repeat_cmd * 4 + new_file * 2 + passed, per step (causal).
    new_file = first view or first edit of a file; passed = test_passed or success_msg."""
    x = encode_run(row, t)
    S = len(SYMBOLS)
    sym = x[:, :S].argmax(1)
    repeat = x[:, S + 3] > 0
    new_file = (x[:, S + 4] > 0) | (x[:, S + 5] > 0)
    passed = (x[:, S + 2] > 0) | (x[:, S + 1] > 0)
    return (sym * 8 + repeat * 4 + new_file * 2 + passed).astype(np.int64)
