"""Prefix features + logistic regression: the context, behaviour and HMM baselines.

One LR per prefix length t, each trained on the train runs still going after t steps
(the same population it is evaluated on).

Feature groups:
    context   log issue length
    behavior  hand-built prefix counts (features.BEHAVIOR_FEATURES)
    hmm       filtered P(z_t = k | x_1..t) + mean log-lik per step
    hmm_hist  trap-history summary of the filtered posteriors (dev_docs/08)
    ngram     symbol unigram + bigram frequencies of the prefix (plain sequence baseline)
    trigram   symbol trigram frequencies; only trigrams present in >= trigram_min_frac of
              the training prefixes at that t are kept (chosen in fit, per t)

HMM groups need an HMM. It is fitted inside `fit` on the train runs whose frozen split
is `hmm_train`, and the LR on those that are `clf_train` (so HMM features of the LR's
training runs are never in-sample). This halves the data each part sees; that's a
design choice of this model, allowed by docs/PROTOCOL.md §2. Fitted HMMs are cached in
models/cache/ by a hash of their exact training issues and settings, so CV folds and
sibling models (hmm, hmm_hist, ...) share them.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression

from ..config import ROOT
from ..features import (BEHAVIOR_FEATURES, CONTEXT_FEATURES, behavior_table,
                        hmm_feature_names, hmm_history_features, hmm_history_names,
                        ngram_features, ngram_names, trigram_matrix, trigram_name)
from ..hmm import CategoricalHMM
from ..parsing import SYMBOLS
from .base import FailurePredictor, prefix_view

HMM_GROUPS = {"hmm", "hmm_hist"}
HMM_DEFAULTS = {"K": 8, "n_init": 10, "n_iter": 100, "tol": 1e-4, "pseudocount": 0.01,
                "max_train_runs": 8000, "max_len": 150, "path": None}


class WithinModelScaler:
    """z-score each column with the acting model's train mean/std (global stats for
    unseen models). Same math as the pre-protocol 05 script (verified in dev_docs/09)."""

    def fit(self, X: pd.DataFrame, model_name: pd.Series) -> "WithinModelScaler":
        X = X.astype(float)
        self.g_mu = X.mean()
        self.g_sd = X.std().replace(0, 1).fillna(1)
        g = X.groupby(model_name.to_numpy())
        self.mu, self.sd = g.mean(), g.std()
        return self

    def transform(self, X: pd.DataFrame, model_name: pd.Series) -> np.ndarray:
        X = X.astype(float).copy()
        names = model_name.to_numpy()
        for m in np.unique(names):
            idx = names == m
            if m in self.mu.index:
                mu, sd = self.mu.loc[m], self.sd.loc[m].replace(0, 1).fillna(1)
            else:
                mu, sd = self.g_mu, self.g_sd
            X.loc[idx] = ((X.loc[idx] - mu) / sd).to_numpy()
        return X.to_numpy()


def _hmm_cache_key(issues: list[str], settings: dict, seed: int) -> str:
    blob = json.dumps({"issues": sorted(issues), "settings": settings, "seed": seed,
                       "n_symbols": len(SYMBOLS)}, sort_keys=True)
    return hashlib.sha256(blob.encode()).hexdigest()[:16]


def fit_or_load_hmm(runs: pd.DataFrame, settings: dict, seed: int,
                    cache_dir: Path | None = None) -> CategoricalHMM:
    """Fit a CategoricalHMM on `runs` exactly as 03_train_hmm.py does (sample
    max_train_runs, cut to max_len), or load it from the cache."""
    s = {**HMM_DEFAULTS, **settings}
    if s.get("path"):
        return CategoricalHMM.load(ROOT / s["path"])
    cache_dir = cache_dir or ROOT / "models" / "cache"
    fit_settings = {k: v for k, v in s.items() if k != "path"}
    key = _hmm_cache_key(list(runs["instance_id"].unique()), fit_settings, seed)
    path = cache_dir / f"hmm_{key}.npz"
    if path.exists():
        return CategoricalHMM.load(path)
    train = runs
    if s["max_train_runs"] and len(train) > s["max_train_runs"]:
        train = train.sample(s["max_train_runs"], random_state=seed)
    L = s["max_len"] or 10**9
    hmm = CategoricalHMM(n_states=s["K"], n_symbols=len(SYMBOLS), n_iter=s["n_iter"],
                         tol=s["tol"], n_init=s["n_init"], pseudocount=s["pseudocount"],
                         random_state=seed)
    hmm.fit([np.asarray(x[:L]) for x in train["symbols"]])
    cache_dir.mkdir(parents=True, exist_ok=True)
    hmm.save(path)
    return hmm


class FeatureLR(FailurePredictor):
    def __init__(self, name: str, groups: list[str], C: float = 1.0,
                 class_weight: str | None = None, normalize_within_model: bool = True,
                 fit_on: str = "all", hmm: dict | None = None,
                 trigram_min_frac: float = 0.01, seed: int = 0):
        """fit_on: which train runs the LR uses when no HMM is involved: "all" (the
        protocol default) or "clf_train" (only to reproduce pre-protocol results).
        With HMM groups the LR always uses clf_train (the HMM uses hmm_train)."""
        self.name, self.groups, self.C, self.class_weight = name, list(groups), C, class_weight
        self.normalize, self.fit_on, self.seed = normalize_within_model, fit_on, seed
        self.trigram_min_frac = trigram_min_frac
        self.tri_cols_: dict[int, np.ndarray] = {}
        self.needs_hmm = bool(HMM_GROUPS & set(self.groups))
        self.stochastic = self.needs_hmm  # only the HMM fit depends on the seed
        self.hmm_settings = {**HMM_DEFAULTS, **(hmm or {})} if self.needs_hmm else None
        unknown = set(self.groups) - {"context", "behavior", "ngram", "trigram", *HMM_GROUPS}
        if unknown:
            raise ValueError(f"unknown feature groups {unknown}")

    # ------------------------------------------------------------------ features
    def columns(self, t: int | None = None) -> list[str]:
        K = self.hmm_.n_states if self.needs_hmm else 0
        names = {"context": CONTEXT_FEATURES, "behavior": BEHAVIOR_FEATURES,
                 "hmm": hmm_feature_names(K) if K else [],
                 "hmm_hist": hmm_history_names(K) if K else [], "ngram": ngram_names(),
                 "trigram": [trigram_name(i) for i in self.tri_cols_.get(t, [])]}
        return [c for g in self.groups for c in names[g]]

    def features(self, pv: pd.DataFrame, t: int) -> pd.DataFrame:
        parts = []
        if {"context", "behavior"} & set(self.groups):
            parts.append(behavior_table(pv, t))
        if "ngram" in self.groups:
            parts.append(pd.DataFrame(ngram_features(list(pv["symbols"]), t),
                                      columns=ngram_names()))
        if "trigram" in self.groups:
            cols = self.tri_cols_[t]
            parts.append(pd.DataFrame(trigram_matrix(list(pv["symbols"]), t)[:, cols].toarray(),
                                      columns=[trigram_name(i) for i in cols]))
        if self.needs_hmm:
            seqs = [np.asarray(s) for s in pv["symbols"]]
            filt = self.hmm_.filter(seqs)
            K = self.hmm_.n_states
            ll = self.hmm_.score_samples(seqs) / np.array([len(s) for s in seqs])
            parts.append(pd.DataFrame(np.column_stack([np.stack([f[-1] for f in filt]), ll]),
                                      columns=hmm_feature_names(K)))
            if "hmm_hist" in self.groups:
                parts.append(pd.DataFrame(hmm_history_features(filt, t),
                                          columns=hmm_history_names(K)))
        return pd.concat(parts, axis=1)[self.columns(t)]

    # ------------------------------------------------------------------ fit/predict
    def fit(self, runs, y_fail, prefixes):
        y_fail = np.asarray(y_fail, bool)
        if self.needs_hmm:
            self.hmm_ = fit_or_load_hmm(runs[runs["split"] == "hmm_train"],
                                        self.hmm_settings, self.seed)
            use = (runs["split"] == "clf_train").to_numpy()
        else:
            use = np.ones(len(runs), bool) if self.fit_on == "all" else \
                (runs["split"] == "clf_train").to_numpy()
        lr_runs, lr_y = runs[use].reset_index(drop=True), y_fail[use]
        self.per_t_ = {}
        for t in prefixes:
            alive = (lr_runs["n_steps"] > t).to_numpy()
            pv = prefix_view(lr_runs[alive], t)
            if "trigram" in self.groups:  # keep trigrams seen in enough training prefixes
                present = (trigram_matrix(list(pv["symbols"]), t) > 0).mean(axis=0).A1
                self.tri_cols_[t] = np.flatnonzero(present >= self.trigram_min_frac)
            X = self.features(pv, t)
            scaler = WithinModelScaler().fit(X, pv["model_name"]) if self.normalize else None
            Xn = scaler.transform(X, pv["model_name"]) if scaler else X.to_numpy(float)
            clf = LogisticRegression(C=self.C, max_iter=2000, class_weight=self.class_weight)
            clf.fit(Xn, lr_y[alive])
            self.per_t_[t] = (scaler, clf)
        return self

    def predict_proba(self, prefix_runs, t):
        scaler, clf = self.per_t_[t]
        X = self.features(prefix_runs, t)
        Xn = scaler.transform(X, prefix_runs["model_name"]) if scaler else X.to_numpy(float)
        return clf.predict_proba(Xn)[:, 1]

    def coefficients(self) -> pd.DataFrame:
        return pd.concat([pd.DataFrame({"method": self.name, "t": t, "feature": self.columns(t),
                                        "coef": clf.coef_[0]})
                          for t, (_, clf) in self.per_t_.items()], ignore_index=True)

    def get_config(self) -> dict[str, Any]:
        return {"name": self.name, "type": "feature_lr", "groups": self.groups, "C": self.C,
                "class_weight": self.class_weight, "normalize_within_model": self.normalize,
                "fit_on": self.fit_on if not self.needs_hmm else "clf_train (hmm: hmm_train)",
                "hmm": self.hmm_settings, "seed": self.seed,
                **({"trigram_min_frac": self.trigram_min_frac,
                    "n_trigrams_kept": {int(t): len(c) for t, c in self.tri_cols_.items()}}
                   if "trigram" in self.groups else {})}
