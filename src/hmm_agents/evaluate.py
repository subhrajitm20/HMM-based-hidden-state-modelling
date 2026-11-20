"""Evaluation harness: identical scoring for every early-failure predictor.

Input is a predictions table, one row per (method, run, t):

    method, run_id, instance_id, t, p_fail, fail, n_steps

where p_fail = predicted P(run fails | first t steps), fail = true outcome, and only
runs with n_steps > t appear (hard rule 3). Any model that can fill this table can
be evaluated and compared; nothing here knows what the model is.

Metrics per (method, t, cohort), each with an issue-level bootstrap 95% CI:
    auroc           P(a failing run is ranked riskier than a successful one)
    auprc_success   average precision with SUCCESS as the positive class, scored by
                    1 - p_fail (chance level = success rate, so it is informative)
    brier           mean squared error of p_fail (calibration + sharpness); compare
                    with brier_prior = fail_rate * (1 - fail_rate), the score of always
                    predicting the base rate
plus auprc_fail (point estimate) for continuity with older results.

The bootstrap resamples ISSUES (all runs of an issue together), because runs of
the same issue are strongly correlated. `paired_diff` uses the same resamples for
two methods, so the CI is on their difference, which is much tighter than
comparing two separate CIs.

Cohorts:
    alive        all runs still going after t steps (the natural deployment cohort;
                 a different population at every t)
    fixed        runs with n_steps >= fixed_min_steps (the same runs at every t, so
                 curves over t are comparable)
    agent=<name> per acting model, if predictions carry an optional model_name column
    seen_repo / unseen_repo
                 alive runs whose repository does / doesn't appear in the training
                 splits (measures repository leakage, dev_docs/04)

`tradeoff` answers the deployment question: if we stop the riskiest q% of runs still
going at t, how many of them were failing, what share of successful runs do we
lose, and what share of remaining compute do we save. Random stopping is included
as the reference.
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd
from scipy import sparse

PRED_COLUMNS = ["method", "run_id", "instance_id", "t", "p_fail", "fail", "n_steps"]


# ---------------------------------------------------------------------------
# Weighted metrics, vectorised over B weight vectors (one per bootstrap sample)
# ---------------------------------------------------------------------------

def _group_sum(M: np.ndarray, G: sparse.csr_matrix) -> np.ndarray:
    """(B x n) dense @ (n x U) sparse -> (B x U) dense."""
    return np.asarray((G.T @ M.T).T)


def _score_groups(score: np.ndarray) -> tuple[sparse.csr_matrix, int]:
    """One-hot (n x U) map from rows to distinct score values, sorted ascending."""
    _, inv = np.unique(score, return_inverse=True)
    U = int(inv.max()) + 1
    G = sparse.csr_matrix((np.ones(len(score)), (np.arange(len(score)), inv)),
                          shape=(len(score), U))
    return G, U


def _auroc_num_den(score, y, W):
    G, _ = _score_groups(score)
    pos = _group_sum(W * y, G)              # B x U (weight of positives per score)
    neg = _group_sum(W * (1 - y), G)
    neg_below = np.cumsum(neg, axis=1) - neg
    return (pos * (neg_below + 0.5 * neg)).sum(axis=1), pos.sum(axis=1) * neg.sum(axis=1)


def weighted_auroc(score: np.ndarray, y: np.ndarray, W: np.ndarray,
                   strata: np.ndarray | None = None) -> np.ndarray:
    """AUROC (ties count 1/2, as in sklearn) for each row of weights W (B x n).

    strata: if given (CV fold of each row), only pairs WITHIN the same stratum are
    compared. Needed for pooled out-of-fold predictions: each fold's model has its own
    intercept, which is anti-correlated with the held-out fold's fail rate, and pooling
    across folds then biases AUROC downward (dev_docs/10)."""
    W = np.atleast_2d(W)
    if strata is None:
        num, den = _auroc_num_den(score, y, W)
    else:
        num = den = 0.0
        for s in np.unique(strata):
            m = strata == s
            n_, d_ = _auroc_num_den(score[m], y[m], W[:, m])
            num, den = num + n_, den + d_
    with np.errstate(invalid="ignore", divide="ignore"):
        return np.where(den > 0, num / den, np.nan)


def weighted_average_precision(score: np.ndarray, y: np.ndarray, W: np.ndarray) -> np.ndarray:
    """Average precision (sklearn's step definition) for each row of weights W."""
    W = np.atleast_2d(W)
    G, _ = _score_groups(-score)                       # descending score = ascending -score
    tp = _group_sum(W * y, G)
    fp = _group_sum(W * (1 - y), G)
    ctp, cfp = np.cumsum(tp, axis=1), np.cumsum(fp, axis=1)
    with np.errstate(invalid="ignore", divide="ignore"):
        prec = np.where(ctp + cfp > 0, ctp / (ctp + cfp), 0.0)
        P = tp.sum(axis=1)
        return np.where(P > 0, (tp * prec).sum(axis=1) / P, np.nan)


def weighted_brier(p: np.ndarray, y: np.ndarray, W: np.ndarray) -> np.ndarray:
    W = np.atleast_2d(W)
    return (W * (p - y) ** 2).sum(axis=1) / W.sum(axis=1)


def issue_bootstrap_weights(instance_ids: np.ndarray, n_boot: int, seed: int,
                            chunk: int = 250):
    """Yield (b x n) weight chunks: each row = how often each run's issue was drawn."""
    issues, idx = np.unique(instance_ids, return_inverse=True)
    rng = np.random.default_rng(seed)
    n_iss = len(issues)
    for start in range(0, n_boot, chunk):
        b = min(chunk, n_boot - start)
        counts = rng.multinomial(n_iss, np.full(n_iss, 1.0 / n_iss), size=b)
        yield counts[:, idx].astype(float)


# ---------------------------------------------------------------------------
# Metric tables
# ---------------------------------------------------------------------------

# s = per-row CV fold (or None). AUROC is computed within folds; AUPRC and Brier are
# pooled (Brier is per-row; AP has no standard within-stratum form, and the fold-
# intercept bias it suffers is small for the models compared here).
METRICS = {
    "auroc": lambda p, y, W, s=None: weighted_auroc(p, y, W, s),
    "auprc_success": lambda p, y, W, s=None: weighted_average_precision(1 - p, 1 - y, W),
    "brier": lambda p, y, W, s=None: weighted_brier(p, y, W),
}


def _strata(g: pd.DataFrame) -> np.ndarray | None:
    return g["fold"].to_numpy() if "fold" in g.columns else None


def _point_and_boot(g: pd.DataFrame, n_boot: int, seed: int) -> dict[str, float]:
    p, y, s = g["p_fail"].to_numpy(float), g["fail"].to_numpy(float), _strata(g)
    ones = np.ones((1, len(p)))
    out = {}
    boots = {m: [] for m in METRICS}
    for W in issue_bootstrap_weights(g["instance_id"].to_numpy(), n_boot, seed):
        for m, f in METRICS.items():
            boots[m].append(f(p, y, W, s))
    for m, f in METRICS.items():
        out[m] = float(f(p, y, ones, s)[0])
        b = np.concatenate(boots[m]) if boots[m] else np.array([np.nan])
        out[f"{m}_lo"], out[f"{m}_hi"] = np.nanpercentile(b, [2.5, 97.5])
    out["auprc_fail"] = float(weighted_average_precision(p, y, ones)[0])
    return out


def add_cohorts(pred: pd.DataFrame, fixed_min_steps: int,
                seen_repos: set[str] | None) -> pd.DataFrame:
    """Long table with a `cohort` column (rows are duplicated across cohorts)."""
    parts = [pred.assign(cohort="alive"),
             pred[pred.n_steps >= fixed_min_steps].assign(cohort="fixed")]
    if seen_repos is not None:
        seen = pred["instance_id"].map(repo_of).isin(seen_repos)
        parts += [pred[seen].assign(cohort="seen_repo"), pred[~seen].assign(cohort="unseen_repo")]
    if "model_name" in pred.columns:  # optional column: per acting model (scope, §9)
        parts += [g.assign(cohort=f"agent={m}") for m, g in pred.groupby("model_name")]
    return pd.concat(parts, ignore_index=True)


def repo_of(instance_id: str) -> str:
    return instance_id.rsplit("-", 1)[0]


def training_repos(split_file: Path) -> set[str]:
    tab = pd.read_csv(split_file)
    return set(tab.loc[tab.split.isin(["hmm_train", "clf_train"]), "instance_id"].map(repo_of))


def compute_metrics(pred: pd.DataFrame, n_boot: int = 1000, seed: int = 0,
                    fixed_min_steps: int = 31,
                    seen_repos: set[str] | None = None) -> pd.DataFrame:
    """One row per (method, cohort, t) with point estimates and 95% CIs."""
    check_predictions(pred)
    rows = []
    for (method, cohort, t), g in add_cohorts(pred, fixed_min_steps, seen_repos).groupby(
            ["method", "cohort", "t"], sort=True):
        if g["fail"].nunique() < 2:
            continue
        rows.append({"method": method, "cohort": cohort, "t": t, "n_runs": len(g),
                     "n_issues": g["instance_id"].nunique(), "fail_rate": g["fail"].mean(),
                     # Brier of always predicting the cohort's fail rate (reference)
                     "brier_prior": g["fail"].mean() * (1 - g["fail"].mean()),
                     **_point_and_boot(g, n_boot, seed)})
    return pd.DataFrame(rows)


def paired_diff(pred: pd.DataFrame, method_a: str, method_b: str, n_boot: int = 1000,
                seed: int = 0, fixed_min_steps: int = 31,
                seen_repos: set[str] | None = None) -> pd.DataFrame:
    """metric(b) - metric(a) per (cohort, t), with a paired issue-bootstrap CI and the
    share of resamples in which b is better (for brier, lower is better)."""
    check_predictions(pred)
    sub = pred[pred.method.isin([method_a, method_b])]
    wide = sub.pivot_table(index=["run_id", "t"], columns="method", values="p_fail")
    if wide.isna().any().any():
        raise ValueError("methods were scored on different runs; cannot pair them")
    meta_cols = ["instance_id", "fail", "n_steps"] + \
        [c for c in ("model_name", "fold") if c in sub.columns]
    meta = sub.drop_duplicates(["run_id", "t"]).set_index(["run_id", "t"])[meta_cols]
    both = wide.join(meta).reset_index().assign(method="pair", p_fail=0.0)
    rows = []
    for (cohort, t), g in add_cohorts(both, fixed_min_steps, seen_repos).groupby(
            ["cohort", "t"], sort=True):
        if g["fail"].nunique() < 2:
            continue
        y, s = g["fail"].to_numpy(float), _strata(g)
        pa, pb = g[method_a].to_numpy(float), g[method_b].to_numpy(float)
        ones = np.ones((1, len(y)))
        row = {"cohort": cohort, "t": t, "n_runs": len(g), "a": method_a, "b": method_b}
        boots = {m: [] for m in METRICS}
        for W in issue_bootstrap_weights(g["instance_id"].to_numpy(), n_boot, seed):
            for m, f in METRICS.items():
                boots[m].append(f(pb, y, W, s) - f(pa, y, W, s))
        for m, f in METRICS.items():
            b = np.concatenate(boots[m])
            row[f"d_{m}"] = float(f(pb, y, ones, s)[0] - f(pa, y, ones, s)[0])
            row[f"d_{m}_lo"], row[f"d_{m}_hi"] = np.nanpercentile(b, [2.5, 97.5])
            row[f"p_b_better_{m}"] = float(np.mean(b < 0 if m == "brier" else b > 0))
        rows.append(row)
    return pd.DataFrame(rows)


def tradeoff(pred: pd.DataFrame, stop_fracs=(0.05, 0.1, 0.2, 0.3, 0.5)) -> pd.DataFrame:
    """Stop the riskiest q of runs alive at t. Compute = remaining steps (n_steps - t).
    With a `fold` column (CV), the riskiest q is taken within each fold, since each
    fold's model would be deployed on its own."""
    rows = []
    for (method, t), g in pred.groupby(["method", "t"], sort=True):
        fail = g["fail"].to_numpy(bool)
        remaining = (g["n_steps"] - t).to_numpy(float)
        p = g["p_fail"].to_numpy(float)
        strata = g["fold"].to_numpy() if "fold" in g.columns else np.zeros(len(g))
        for q in stop_fracs:
            stop = np.zeros(len(g), bool)
            for s_ in np.unique(strata):
                idx = np.flatnonzero(strata == s_)
                stop[idx[np.argsort(-p[idx], kind="stable")[:int(round(q * len(idx)))]]] = True
            k = int(stop.sum())
            rows.append({
                "method": method, "t": t, "stop_frac": q, "n_stopped": k,
                "fail_rate": fail.mean(),
                "precision_fail": fail[stop].mean() if k else np.nan,
                "failures_caught": (fail & stop).sum() / max(fail.sum(), 1),
                "successes_lost": (~fail & stop).sum() / max((~fail).sum(), 1),
                "compute_saved": remaining[stop].sum() / remaining.sum(),
                # random stopping: precision = fail_rate, successes lost = q,
                # compute saved ~ q (in expectation)
            })
    return pd.DataFrame(rows)


def check_predictions(pred: pd.DataFrame) -> None:
    missing = set(PRED_COLUMNS) - set(pred.columns)
    if missing:
        raise ValueError(f"predictions missing columns {sorted(missing)}")
    if (pred["n_steps"] <= pred["t"]).any():
        raise ValueError("predictions include runs with n_steps <= t (hard rule 3)")
    if pred.duplicated(["method", "run_id", "t"]).any():
        raise ValueError("duplicate (method, run_id, t) rows")
    if not pred["p_fail"].between(0, 1).all():
        raise ValueError("p_fail must be a probability in [0, 1]")


def evaluate_experiment(exp_dir: Path, split_file: Path | None, n_boot: int, seed: int,
                        fixed_min_steps: int, stop_fracs) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Read <exp_dir>/predictions.parquet; write metrics.csv and tradeoff.csv."""
    pred = pd.read_parquet(exp_dir / "predictions.parquet")
    seen = training_repos(split_file) if split_file and split_file.exists() else None
    metrics = compute_metrics(pred, n_boot, seed, fixed_min_steps, seen)
    trade = tradeoff(pred, stop_fracs)
    metrics.to_csv(exp_dir / "metrics.csv", index=False)
    trade.to_csv(exp_dir / "tradeoff.csv", index=False)
    return metrics, trade


def format_metrics(metrics: pd.DataFrame, cohort: str = "alive",
                   metric: str = "auroc") -> pd.DataFrame:
    """Wide table: rows = t, columns = methods, cells = 'point [lo, hi]'."""
    m = metrics[metrics.cohort == cohort].copy()
    m["cell"] = [f"{r[metric]:.3f} [{r[metric + '_lo']:.3f}, {r[metric + '_hi']:.3f}]"
                 for _, r in m.iterrows()]
    return m.pivot(index="t", columns="method", values="cell")


def print_report(metrics: pd.DataFrame, trade: pd.DataFrame | None = None,
                 paired: pd.DataFrame | None = None) -> None:
    """Human-readable summary of what the harness wrote to disk."""
    pd.set_option("display.width", 250)
    pd.set_option("display.max_columns", None)
    alive = metrics[metrics.cohort == "alive"]
    print("\nCohort 'alive' (runs still going after t):")
    print(alive.groupby("t")[["n_runs", "n_issues", "fail_rate", "brier_prior"]].first().round(3))
    for metric, note in [("auroc", "higher is better; 0.5 = chance"),
                         ("auprc_success", "success = positive; chance = 1 - fail_rate"),
                         ("brier", "lower is better; compare with brier_prior above")]:
        print(f"\n{metric.upper()} [95% issue-bootstrap CI]  ({note})")
        print(format_metrics(metrics, "alive", metric))
    print("\nAUROC by cohort (point estimates):")
    print(metrics.pivot_table(index=["cohort", "t"], columns="method", values="auroc").round(3))
    if paired is not None and len(paired):
        print("\nPaired differences, b - a (same issue resamples):")
        for _, r in paired[paired.cohort == "alive"].iterrows():
            print(f"  t={r.t:3d}  {r.b} - {r.a}:  dAUROC={r.d_auroc:+.3f} "
                  f"[{r.d_auroc_lo:+.3f}, {r.d_auroc_hi:+.3f}]  P(b better)={r.p_b_better_auroc:.2f}")
    if trade is not None and len(trade):
        t10 = trade[trade.t == (10 if (trade.t == 10).any() else trade.t.min())]
        print(f"\nStopping trade-off at t={t10.t.iloc[0]} (random stopping: precision = fail "
              "rate, successes lost = stop_frac):")
        print(t10.drop(columns=["t", "n_stopped"]).round(3).to_string(index=False))
