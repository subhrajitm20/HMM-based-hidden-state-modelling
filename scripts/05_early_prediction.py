"""Step 5: early failure prediction from the first t steps.

For each prefix length t: forward-filtered HMM state probabilities + behavior
features -> logistic regression (trained on clf_train), evaluated on val/test.
Several feature sets are compared so we can tell whether the HMM adds anything.

Outputs: results/early_prediction_<split>.csv, results/figures/auroc_vs_t_<split>.png
"""
import argparse
import datetime
import getpass
import subprocess

import pandas as pd
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score, roc_auc_score

from hmm_agents.config import ROOT, load_config
from hmm_agents.features import (BEHAVIOR_FEATURES, CONTEXT_FEATURES, build_prefix_table,
                                 hmm_feature_names, normalize_within_model)
from hmm_agents.hmm import CategoricalHMM
from hmm_agents.viz import plot_auroc

ap = argparse.ArgumentParser()
ap.add_argument("--config", default=None)
ap.add_argument("--eval-split", default="val", choices=["val", "test"],
                help="use 'test' only once, for the final report (needs --final)")
ap.add_argument("--final", action="store_true",
                help="required with --eval-split test; every use is logged")
args = ap.parse_args()
if args.eval_split == "test":
    if not args.final:
        raise SystemExit("Refusing to score the test split without --final "
                         "(hard rule 1 in CLAUDE.md). Use --eval-split val.")
    commit = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT,
                            capture_output=True, text=True).stdout.strip() or "unknown"
    log = ROOT / "logs" / "test_access.log"
    log.parent.mkdir(exist_ok=True)
    with open(log, "a", encoding="utf-8") as f:
        f.write(f"{datetime.datetime.now().isoformat(timespec='seconds')}\t{getpass.getuser()}"
                f"\tcommit={commit}\tconfig={args.config or 'default'}\n")
    print(f"TEST SPLIT ACCESS logged to {log}")
cfg = load_config(args.config)
ec = cfg["early"]

hmm = CategoricalHMM.load(cfg["paths"]["models"] / "hmm_best.npz")
df = pd.read_parquet(cfg["paths"]["processed"] / "runs.parquet")
df = df[df.split.isin(["clf_train", args.eval_split])].reset_index(drop=True)

HMM_F = hmm_feature_names(hmm.n_states)
FEATURE_SETS = {
    "context_only": CONTEXT_FEATURES,
    "behavior": BEHAVIOR_FEATURES + CONTEXT_FEATURES,
    "hmm": HMM_F + CONTEXT_FEATURES,
    "hmm+behavior": HMM_F + BEHAVIOR_FEATURES + CONTEXT_FEATURES,
}
ALL_COLS = sorted(set(sum(FEATURE_SETS.values(), [])))

rows = []
for t in ec["prefixes"]:
    tab = build_prefix_table(df, hmm, t)
    tr, ev = tab[tab.split == "clf_train"], tab[tab.split == args.eval_split]
    if tr.target.nunique() < 2 or ev.target.nunique() < 2:
        print(f"t={t}: not enough runs of both classes, skipping")
        continue
    if ec["normalize_within_model"]:
        tr, ev = normalize_within_model(tr, [ev], ALL_COLS)
    y_tr, y_ev = ~tr.target.to_numpy(), ~ev.target.to_numpy()  # positive class = FAILURE
    for name, cols in FEATURE_SETS.items():
        clf = LogisticRegression(C=ec["C"], max_iter=2000, class_weight="balanced")
        clf.fit(tr[cols].to_numpy(), y_tr)
        p = clf.predict_proba(ev[cols].to_numpy())[:, 1]
        rows.append({"t": t, "features": name, "n_train": len(tr), "n_eval": len(ev),
                     "fail_rate_eval": y_ev.mean(), "auroc": roc_auc_score(y_ev, p),
                     "auprc": average_precision_score(y_ev, p)})
        print(f"t={t:3d}  {name:<14} AUROC={rows[-1]['auroc']:.3f}  "
              f"AUPRC={rows[-1]['auprc']:.3f}  (n_eval={len(ev)}, fail rate={y_ev.mean():.2f})")

out = pd.DataFrame(rows)
out.to_csv(cfg["paths"]["results"] / f"early_prediction_{args.eval_split}.csv", index=False)
plot_auroc(out, cfg["paths"]["results"] / "figures", args.eval_split)
