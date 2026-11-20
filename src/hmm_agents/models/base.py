"""The contract every early-failure model implements (docs/PROTOCOL.md).

    model.fit(train_runs, y_fail, prefixes)   # full train runs (no labels inside) + labels
    model.predict_proba(prefix_runs, t)       # prefix_runs = prefix_view(runs, t)
    model.explain(prefix_runs, t)             # optional (checklist item 11)

Causality is enforced structurally: at prediction time a model only ever receives
`prefix_view(runs, t)`, in which every per-step column is cut to the first t steps and
only whitelisted per-run columns are kept (no outcome, length, or split). It cannot see the future even by accident.
"""
from __future__ import annotations

import pickle
from abc import ABC, abstractmethod
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

# per-step list columns in runs.parquet
STEP_COLUMNS = ["symbols", "actions", "errors", "commands", "viewed_files", "edited_files",
                "test_passed", "no_match", "success_msg"]
# per-run columns a model may see at prediction time (a WHITELIST: anything else, e.g.
# target, exit_status, n_steps, split, or any column added later, is hidden)
VISIBLE_RUN_COLUMNS = ["run_id", "instance_id", "model_name", "issue_len"]


def prefix_view(runs: pd.DataFrame, t: int) -> pd.DataFrame:
    """What a model may see about each run after t steps. model_name is visible only
    for within-model z-scoring (hard rule 4: never as a feature)."""
    keep = [c for c in VISIBLE_RUN_COLUMNS + STEP_COLUMNS if c in runs.columns]
    out = runs[keep].reset_index(drop=True).copy()
    for c in STEP_COLUMNS:
        if c in out.columns:
            out[c] = [v[:t] for v in out[c]]
    out["t"] = t
    return out


def group_holdout(runs: pd.DataFrame, frac: float, seed: int) -> tuple[np.ndarray, np.ndarray]:
    """Split TRAIN runs into (fit_mask, holdout_mask) by ISSUE, for early stopping or
    internal model selection inside `fit`. Never split by run: runs of the same issue are
    strongly correlated, so a run-level holdout leaks and stops training too late."""
    issues = np.array(sorted(runs["instance_id"].unique()))
    rng = np.random.default_rng(seed)
    held = set(rng.choice(issues, size=max(1, int(round(frac * len(issues)))), replace=False))
    hold = runs["instance_id"].isin(held).to_numpy()
    return ~hold, hold


class FailurePredictor(ABC):
    """Base class. Subclasses set `name` and implement fit / predict_proba.

    `stochastic`: True if the fitted model depends on the seed (EM, neural nets). The
    runner repeats stochastic models over the experiment's seeds (docs/PROTOCOL.md §3)
    and fits deterministic ones once.
    """

    name: str = "unnamed"
    stochastic: bool = True

    @abstractmethod
    def fit(self, runs: pd.DataFrame, y_fail: np.ndarray,
            prefixes: list[int]) -> "FailurePredictor":
        """runs: full TRAIN runs (all columns except `target`, incl. n_steps and split,
        which a model may use to organise its own training). y_fail: bool per run.
        prefixes: the t values predict_proba will be called with."""

    @abstractmethod
    def predict_proba(self, prefix_runs: pd.DataFrame, t: int) -> np.ndarray:
        """P(fail | first t steps) for each row of prefix_view(runs, t)."""

    def explain(self, prefix_runs: pd.DataFrame, t: int) -> list[dict] | None:
        return None

    def get_config(self) -> dict[str, Any]:
        return {"name": self.name}

    # Persistence: pickle by default. Override for models that hold e.g. torch modules
    # (save the state_dict + config instead).
    def save(self, path: Path) -> None:
        with open(path, "wb") as f:
            pickle.dump(self, f, protocol=pickle.HIGHEST_PROTOCOL)

    @classmethod
    def load(cls, path: Path) -> "FailurePredictor":
        with open(path, "rb") as f:
            return pickle.load(f)
