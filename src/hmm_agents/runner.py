"""Experiment runner: the one place models are trained and scored (docs/PROTOCOL.md).

    mode "cv"   5-fold CV inside train (hmm_train + clf_train), frozen folds; all
                development decisions are made here (§3)
    mode "val"  fit on all train, score val; needs a pre-declared `claim`; logged (§4)
    mode "test" same on test; needs final=True; logged (§6)

Every model gets the same train runs (§2), only ever sees prefix_view(runs, t) at
prediction time, and must pass the prefix-invariance / batch-independence check
(§7). Output: results/<experiment>/<mode>/ with predictions, metrics, provenance.
"""
from __future__ import annotations

import datetime
import getpass
import hashlib
import subprocess
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import yaml

from .config import ROOT
from .evaluate import (compute_metrics, paired_diff, print_report, tradeoff,
                       training_repos)
from .features import clear_feature_cache
from .models import FailurePredictor, build_model, prefix_view
from .models.base import STEP_COLUMNS
from .splits import TRAIN_SPLITS, load_folds

MODES = ("cv", "val", "test")


# ---------------------------------------------------------------------------
# Leakage / causality check (§7)
# ---------------------------------------------------------------------------

def check_prefix_invariance(model: FailurePredictor, runs: pd.DataFrame, t: int,
                            n: int = 200, seed: int = 0) -> None:
    """Predictions at t must not change when (a) everything after step t is altered
    and the outcome/length flipped, or (b) the batch is reordered or split."""
    alive = runs[runs["n_steps"] > t]
    if len(alive) == 0:
        return
    sample = alive.sample(min(n, len(alive)), random_state=seed).reset_index(drop=True)
    base = model.predict_proba(prefix_view(sample, t), t)

    future = sample.copy()
    for c in STEP_COLUMNS:
        if c in future.columns:
            future[c] = [np.concatenate([np.asarray(v[:t]), np.asarray(v[t:])[::-1],
                                         np.asarray(v[:1])]) for v in future[c]]
    future["n_steps"] = future["n_steps"] + 1
    if "target" in future.columns:
        future["target"] = ~future["target"].astype(bool)
    if not np.allclose(base, model.predict_proba(prefix_view(future, t), t), atol=1e-9):
        raise AssertionError(f"{model.name}: prediction at t={t} depends on steps after t")

    perm = np.random.default_rng(seed).permutation(len(sample))
    shuffled = model.predict_proba(prefix_view(sample.iloc[perm], t), t)
    if not np.allclose(base[perm], shuffled, atol=1e-9):
        raise AssertionError(f"{model.name}: prediction depends on batch order")
    half = len(sample) // 2
    if half:
        part = model.predict_proba(prefix_view(sample.iloc[:half], t), t)
        if not np.allclose(base[:half], part, atol=1e-9):
            raise AssertionError(f"{model.name}: prediction depends on batch composition")


# ---------------------------------------------------------------------------
# Provenance (§8)
# ---------------------------------------------------------------------------

def _sha(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()[:16]


def provenance(cfg: dict) -> dict[str, Any]:
    def git(*a):
        return subprocess.run(["git", *a], cwd=ROOT, capture_output=True,
                              text=True).stdout.strip()
    return {
        "timestamp": datetime.datetime.now().isoformat(timespec="seconds"),
        "git_commit": git("rev-parse", "--short", "HEAD") or "unknown",
        "git_dirty": bool(git("status", "--porcelain", "--untracked-files=no")),
        "runs_parquet_sha": _sha(cfg["paths"]["processed"] / "runs.parquet"),
        "splits_sha": _sha(ROOT / cfg["split"]["file"]),
        "folds_sha": _sha(ROOT / cfg["split"]["folds_file"]),
        "seed": cfg["seed"],
    }


def _log_access(mode: str, exp: dict, prov: dict) -> None:
    log = ROOT / "logs" / f"{mode}_runs.log" if mode == "val" else \
        ROOT / "logs" / "test_access.log"
    log.parent.mkdir(exist_ok=True)
    with open(log, "a", encoding="utf-8") as f:
        f.write(f"{prov['timestamp']}\t{getpass.getuser()}\texp={exp['name']}"
                f"\tcommit={prov['git_commit']}{'+dirty' if prov['git_dirty'] else ''}"
                f"\tclaim={exp.get('claim', '')!r}\n")


# ---------------------------------------------------------------------------
# Running
# ---------------------------------------------------------------------------

def _predict_rows(model, runs, t) -> pd.DataFrame:
    alive = runs[runs["n_steps"] > t].reset_index(drop=True)
    p = model.predict_proba(prefix_view(alive, t), t)
    return pd.DataFrame({"method": model.name, "run_id": alive["run_id"].to_numpy(),
                         "instance_id": alive["instance_id"].to_numpy(), "t": t,
                         "p_fail": np.asarray(p, float), "fail": ~alive["target"].to_numpy(bool),
                         "n_steps": alive["n_steps"].to_numpy(),
                         "model_name": alive["model_name"].to_numpy()})


def _fit(spec, train, prefixes, seed) -> FailurePredictor:
    model = build_model(spec, seed=seed)
    return model.fit(train.drop(columns=["target"]), ~train["target"].to_numpy(bool),
                     prefixes)


def run_experiment(exp: dict, cfg: dict, mode: str, final: bool = False,
                   n_boot: int | None = None) -> Path:
    """exp: parsed configs/experiments/<name>.yaml. Returns the output directory."""
    if mode not in MODES:
        raise ValueError(f"mode must be one of {MODES}")
    if mode == "test" and not final:
        raise SystemExit("Refusing to score test without final=True (docs/PROTOCOL.md §6).")
    if mode in ("val", "test") and not exp.get("claim"):
        raise SystemExit("val/test runs need a pre-declared `claim` in the experiment file "
                         "(docs/PROTOCOL.md §4).")
    clear_feature_cache()
    seed, prefixes = cfg["seed"], exp.get("prefixes", cfg["early"]["prefixes"])
    ev = cfg["eval"]
    n_boot = ev["n_boot"] if n_boot is None else n_boot

    runs = pd.read_parquet(cfg["paths"]["processed"] / "runs.parquet")
    train = runs[runs["split"].isin(TRAIN_SPLITS)].reset_index(drop=True)
    prov = provenance(cfg)
    out = cfg["paths"]["results"] / exp["name"] / mode
    out.mkdir(parents=True, exist_ok=True)
    if mode in ("val", "test"):
        _log_access(mode, exp, prov)

    preds, coefs, configs = [], [], {}
    for spec in exp["models"]:
        name = spec["name"]
        print(f"\n== {name} ({mode})")
        if mode == "cv":
            folds = train["instance_id"].map(load_folds(ROOT / cfg["split"]["folds_file"]))
            if folds.isna().any():
                raise ValueError("train issues missing from folds file")
            for k in sorted(folds.unique()):
                tr, ho = train[folds != k].reset_index(drop=True), train[folds == k].reset_index(drop=True)
                model = _fit(spec, tr, prefixes, seed)
                if k == folds.min():
                    for t in prefixes:
                        check_prefix_invariance(model, ho, t, seed=seed)
                preds += [_predict_rows(model, ho, t) for t in prefixes]
                print(f"   fold {int(k)}: fit on {len(tr):,} runs, scored {len(ho):,}")
        else:
            held = runs[runs["split"] == mode].reset_index(drop=True)
            model = _fit(spec, train, prefixes, seed)
            for t in prefixes:
                check_prefix_invariance(model, held, t, seed=seed)
            preds += [_predict_rows(model, held, t) for t in prefixes]
            if hasattr(model, "coefficients"):
                coefs.append(model.coefficients())
            print(f"   fit on {len(train):,} train runs, scored {len(held):,} {mode} runs")
        configs[name] = model.get_config()
        print("   prefix-invariance check passed")

    pred = pd.concat(preds, ignore_index=True)
    if mode == "cv":  # within-fold AUROC / trade-off (dev_docs/10)
        pred["fold"] = pred["instance_id"].map(load_folds(ROOT / cfg["split"]["folds_file"]))
    pred.to_parquet(out / "predictions.parquet", index=False)
    if coefs:
        pd.concat(coefs, ignore_index=True).to_csv(out / "coefficients.csv", index=False)
    score_predictions(pred, exp, cfg, mode, out, n_boot, prov, configs, prefixes)
    return out


def score_predictions(pred, exp, cfg, mode, out, n_boot, prov=None, configs=None,
                      prefixes=None) -> None:
    """Score a predictions table and write metrics / tradeoff / paired / config."""
    seed, ev = cfg["seed"], cfg["eval"]

    # in CV every issue is a train issue, so seen/unseen-repo cohorts are meaningless
    seen = None if mode == "cv" else training_repos(ROOT / cfg["split"]["file"])
    print(f"\nBootstrapping {n_boot} issue resamples ...")
    metrics = compute_metrics(pred, n_boot, seed, ev["fixed_min_steps"], seen)
    trade = tradeoff(pred, ev["stop_fracs"])
    paired = pd.concat([paired_diff(pred, a, b, n_boot, seed, ev["fixed_min_steps"], seen)
                        for a, b in exp.get("paired", [])], ignore_index=True) \
        if exp.get("paired") else pd.DataFrame()
    metrics.to_csv(out / "metrics.csv", index=False)
    trade.to_csv(out / "tradeoff.csv", index=False)
    paired.to_csv(out / "paired.csv", index=False)
    with open(out / "config.yaml", "w", encoding="utf-8") as f:
        yaml.safe_dump({"experiment": exp, "mode": mode, "provenance": prov,
                        "models": configs, "prefixes": prefixes, "n_boot": n_boot,
                        "leakage_check": "passed"}, f, sort_keys=False)
    print_report(metrics, trade, paired)


def rescore(exp: dict, cfg: dict, mode: str, n_boot: int | None = None) -> Path:
    """Re-score saved predictions (e.g. after a harness fix) without refitting.
    Provenance of the original fit is kept; the rescoring is noted in config.yaml."""
    out = cfg["paths"]["results"] / exp["name"] / mode
    pred = pd.read_parquet(out / "predictions.parquet")
    if mode == "cv":
        pred["fold"] = pred["instance_id"].map(load_folds(ROOT / cfg["split"]["folds_file"]))
    with open(out / "config.yaml", encoding="utf-8") as f:
        old = yaml.safe_load(f)
    n_boot = cfg["eval"]["n_boot"] if n_boot is None else n_boot
    prov = {**old["provenance"], "rescored_at": provenance(cfg)["timestamp"],
            "rescored_commit": provenance(cfg)["git_commit"]}
    score_predictions(pred, exp, cfg, mode, out, n_boot, prov, old["models"], old["prefixes"])
    return out
