"""exp03: are the HMM's failure "traps" stable, and do they matter at the run level?

Uses training data only (the 5 CV folds); val and test are not touched. The HMMs are the
ones the CV runner caches (fitted on 4 folds), so the held-out fold is new data for them.

Part A, stability. Each (fold, seed) fit is matched to a reference fit (fold 0, seed 0)
with the Hungarian algorithm on the Jensen-Shannon distance between emission rows. For
each reference state we report how close its match is in every fit, how long the state
lasts, and how often runs that enter it succeed.

Part B, confounds (seed 0, held-out predictions over all 5 folds):
  B1  entry decided by Viterbi over the whole run (how the trap tables were made before):
      success if entered vs not, raw and adjusted for run length (within length bins).
  B2  entry decided causally: the filtered most-likely state held for 3+ steps within the
      first t steps, among runs still going at t (t = 10, 20). Two estimates:
        pooled  fail rate if entered minus fail rate if not
        within  issue fixed-effects slope, i.e. how much more often a run that entered
                the trap fails than the other runs of the same issue
      both with 95% issue-bootstrap intervals.

    .venv/bin/python scripts/experiments/exp03_trap_validity.py [--K 8] [--seeds 0 1 2]
"""
from __future__ import annotations

import argparse

import numpy as np
import pandas as pd
from scipy.optimize import linear_sum_assignment
from scipy.spatial.distance import jensenshannon

from hmm_agents.config import ROOT, load_config
from hmm_agents.features import ENTER_RUN, _longest_run, history_from_filtered
from hmm_agents.models.feature_lr import fit_or_load_hmm
from hmm_agents.parsing import SYMBOLS
from hmm_agents.splits import TRAIN_SPLITS, load_folds

N_BOOT = 1000
PREFIXES = [10, 20]
LEN_BINS = [0, 10, 15, 20, 30, 45, 70, 10**6]


def top_symbols(B_row: np.ndarray, n: int = 3) -> str:
    return ", ".join(f"{SYMBOLS[v]} {B_row[v]:.2f}" for v in np.argsort(-B_row)[:n])


def match(ref_B: np.ndarray, B: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """perm[i] = state of `B` matched to reference state i; js[i] = its JS distance."""
    K = len(ref_B)
    cost = np.array([[jensenshannon(ref_B[i], B[j], base=2) for j in range(K)] for i in range(K)])
    r, c = linear_sum_assignment(cost)
    perm = np.empty(K, int)
    perm[r] = c
    return perm, cost[np.arange(K), perm]


def viterbi_entered(paths: list[np.ndarray], K: int) -> np.ndarray:
    return np.array([[_longest_run(p == k) >= ENTER_RUN for k in range(K)] for p in paths])


def boot_weights(issues: np.ndarray, rng) -> tuple[np.ndarray, np.ndarray]:
    """(codes per row, (N_BOOT, n_issues) multinomial issue counts)."""
    uniq, codes = np.unique(issues, return_inverse=True)
    W = rng.multinomial(len(uniq), np.full(len(uniq), 1 / len(uniq)), size=N_BOOT)
    return codes, W


def pooled_and_within(x: np.ndarray, y: np.ndarray, issues: np.ndarray, rng) -> dict:
    """x: entered (0/1), y: fail (0/1). Pooled risk difference and issue fixed-effects
    slope, each with an issue-bootstrap CI (per-issue sufficient statistics)."""
    codes, W = boot_weights(issues, rng)
    n_i = np.bincount(codes)
    sx = np.bincount(codes, x); sy = np.bincount(codes, y); sxy = np.bincount(codes, x * y)
    sxx = np.bincount(codes, x * x)
    # within-issue: sum over issues of (sxy - sx*sy/n), (sxx - sx^2/n)
    wxy = sxy - sx * sy / n_i
    wxx = sxx - sx * sx / n_i
    # pooled RD = P(y|x=1) - P(y|x=0)
    def rd(w):
        a = w @ sxy; b = w @ sx; c = w @ (sy - sxy); d = w @ (n_i - sx)
        return a / b - c / d
    one = np.ones(len(n_i))
    with np.errstate(invalid="ignore", divide="ignore"):
        pooled = rd(one); pooled_b = np.array([rd(w) for w in W])
        within = (one @ wxy) / (one @ wxx); within_b = (W @ wxy) / (W @ wxx)
    ci = lambda b: np.nanpercentile(b, [2.5, 97.5])
    return {"n_entered": int(x.sum()), "succ_entered": 1 - y[x == 1].mean() if x.sum() else np.nan,
            "succ_not": 1 - y[x == 0].mean(),
            "pooled_rd": pooled, "pooled_lo": ci(pooled_b)[0], "pooled_hi": ci(pooled_b)[1],
            "within_slope": within, "within_lo": ci(within_b)[0], "within_hi": ci(within_b)[1],
            "n_issues_informative": int((wxx > 1e-12).sum())}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--K", type=int, default=8)
    ap.add_argument("--seeds", type=int, nargs="+", default=[0, 1, 2])
    args = ap.parse_args()
    K = args.K
    tag = f"K{K}" if args.seeds[0] == 0 else f"K{K}_ref_seed{args.seeds[0]}"
    out = ROOT / "results" / "experiments" / "exp03" / tag
    out.mkdir(parents=True, exist_ok=True)
    cfg = load_config()
    runs = pd.read_parquet(cfg["paths"]["processed"] / "runs.parquet")
    train = runs[runs["split"].isin(TRAIN_SPLITS)].reset_index(drop=True)
    assert set(train["split"]) <= set(TRAIN_SPLITS)
    folds = train["instance_id"].map(load_folds(ROOT / cfg["split"]["folds_file"]))
    assert not folds.isna().any()
    fold_ids = sorted(folds.unique())
    rng = np.random.default_rng(0)

    # ---------------------------------------------------------------- Part A
    fits = {}
    for s in args.seeds:
        for f in fold_ids:
            fits[(f, s)] = fit_or_load_hmm(train[folds != f].reset_index(drop=True), {"K": K}, s)
            print(f"fit fold {f} seed {s}: train LL/step {max(fits[(f, s)].restart_ll_ or [np.nan]):.4f}")
    ref = fits[(fold_ids[0], args.seeds[0])]
    refB = ref.emissionprob_
    names = [top_symbols(refB[k]) for k in range(K)]

    rowsA, perms = [], {}
    for (f, s), h in fits.items():
        perm, js = match(refB, h.emissionprob_)
        perms[(f, s)] = perm
        ho = train[folds == f].reset_index(drop=True)
        ent = viterbi_entered(h.viterbi([np.asarray(x) for x in ho["symbols"]]), K)[:, perm]
        succ = ho["target"].to_numpy(bool)
        for i in range(K):
            j = perm[i]
            a = h.transmat_[j, j]
            rowsA.append({"fold": f, "seed": s, "ref_state": i, "matched_state": j, "js": js[i],
                          "self_trans": a, "dwell": 1 / (1 - a), "enter_rate": ent[:, i].mean(),
                          "succ_if_entered": succ[ent[:, i]].mean() if ent[:, i].any() else np.nan,
                          "top_symbols": top_symbols(h.emissionprob_[j])})
    A = pd.DataFrame(rowsA)
    A.to_csv(out / "stability_all_fits.csv", index=False)
    stab = A.groupby("ref_state").agg(
        js_median=("js", "median"), js_max=("js", "max"),
        frac_js_lt_0_1=("js", lambda v: (v < 0.1).mean()),
        dwell_mean=("dwell", "mean"), dwell_min=("dwell", "min"), dwell_max=("dwell", "max"),
        enter_rate=("enter_rate", "mean"),
        succ_if_entered_mean=("succ_if_entered", "mean"),
        succ_if_entered_min=("succ_if_entered", "min"),
        succ_if_entered_max=("succ_if_entered", "max"))
    stab.insert(0, "ref_top_symbols", names)
    stab.to_csv(out / "stability.csv")

    # ---------------------------------------------------------------- Part B
    s0 = args.seeds[0]
    parts = []
    for f in fold_ids:
        h, perm = fits[(f, s0)], perms[(f, s0)]
        ho = train[folds == f].reset_index(drop=True)
        seqs = [np.asarray(x) for x in ho["symbols"]]
        ev = viterbi_entered(h.viterbi(seqs), K)[:, perm]
        filt = h.filter([x[:max(PREFIXES)] for x in seqs])
        d = pd.DataFrame({"run_id": ho["run_id"], "instance_id": ho["instance_id"],
                          "fail": (~ho["target"].to_numpy(bool)).astype(float),
                          "n_steps": ho["n_steps"]})
        for i in range(K):
            d[f"ev_{i}"] = ev[:, i]
        for t in PREFIXES:
            ent_t = np.zeros((len(ho), K), bool)
            for r, F in enumerate(filt):
                if len(F) >= t:  # alive filter applied below (n_steps > t)
                    ent_t[r] = history_from_filtered(F[:t])[2 * K:3 * K][perm] > 0.5
            for i in range(K):
                d[f"e{t}_{i}"] = ent_t[:, i]
        parts.append(d)
    D = pd.concat(parts, ignore_index=True)
    D["len_bin"] = pd.cut(D["n_steps"], LEN_BINS, right=True)

    rowsB = []
    for i in range(K):
        e = D[f"ev_{i}"].to_numpy()
        succ = 1 - D["fail"].to_numpy()
        raw = succ[~e].mean() - succ[e].mean() if e.any() else np.nan
        adj_num = adj_den = 0.0
        for _, g in D.groupby("len_bin", observed=True):
            ge = g[f"ev_{i}"].to_numpy()
            if ge.any() and (~ge).any():
                gs = 1 - g["fail"].to_numpy()
                adj_num += ge.sum() * (gs[~ge].mean() - gs[ge].mean())
                adj_den += ge.sum()
        row = {"ref_state": i, "ref_top_symbols": names[i],
               "B1_enter_rate": e.mean(), "B1_succ_if_entered": succ[e].mean() if e.any() else np.nan,
               "B1_succ_if_not": succ[~e].mean(),
               "B1_succ_drop_raw": raw, "B1_succ_drop_len_adjusted": adj_num / adj_den if adj_den else np.nan,
               "B1_median_len_entered": D.loc[e, "n_steps"].median() if e.any() else np.nan,
               "B1_median_len_not": D.loc[~e, "n_steps"].median()}
        for t in PREFIXES:
            alive = D["n_steps"] > t
            x = D.loc[alive, f"e{t}_{i}"].to_numpy(float)
            y = D.loc[alive, "fail"].to_numpy()
            if x.sum() < 20:
                continue
            r = pooled_and_within(x, y, D.loc[alive, "instance_id"].to_numpy(), rng)
            row.update({f"t{t}_{k}": v for k, v in r.items()})
        rowsB.append(row)
    B = pd.DataFrame(rowsB)
    B.to_csv(out / "confounds.csv", index=False)

    with open(out / "summary.txt", "w") as fh:
        pd.set_option("display.width", 250); pd.set_option("display.max_columns", 40)
        for title, df in [("A. stability (matched to fold 0 seed 0)", stab.round(3)),
                          ("B. confounds", B.round(3).T)]:
            print(f"\n== {title}\n{df}", file=fh)
    print((out / "summary.txt").read_text())


if __name__ == "__main__":
    main()
