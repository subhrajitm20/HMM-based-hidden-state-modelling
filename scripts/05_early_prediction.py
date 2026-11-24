"""Step 5: early failure prediction from the first t steps.

For each prefix length t: features computed from steps 1..t only -> logistic
regression (trained on clf_train), evaluated on val/test. Several feature sets
are compared so we can tell whether the HMM adds anything:

  context_only      issue length only (a floor)
  behavior          hand-made counts over the prefix
  markov            first-order Markov chain on the symbols: no hidden states
  hmm_snapshot      HMM belief at step t + prefix log-lik (no memory of earlier steps)
  hmm               hmm_snapshot + HMM memory (mean belief so far, max sticky-loop belief)
  markov+behavior   markov + behavior
  hmm+behavior      hmm + behavior

The Markov chain is fitted on the same hmm_train runs as the HMM.

Outputs: results/early_prediction_<split>.csv, results/early_predictions_<split>.parquet
         (one row per run x t x feature set, for 05b_bootstrap_ci.py),
         results/figures/auroc_vs_t_<split>.png
"""
import argparse

import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score, roc_auc_score

from hmm_agents.config import load_config
from hmm_agents.features import (BEHAVIOR_FEATURES, CONTEXT_FEATURES, MARKOV_FEATURES,
                                 build_prefix_table, hmm_feature_names, hmm_memory_feature_names,
                                 normalize_within_model, sticky_states)
from hmm_agents.hmm import CategoricalHMM
from hmm_agents.markov import MarkovChain
from hmm_agents.parsing import SYMBOLS
from hmm_agents.viz import plot_auroc

ap = argparse.ArgumentParser()
ap.add_argument("--config", default=None)
ap.add_argument("--eval-split", default="val", choices=["val", "test"],
                help="use 'test' only once, for the final report")
args = ap.parse_args()
cfg = load_config(args.config)
ec, hc = cfg["early"], cfg["hmm"]
res = cfg["paths"]["results"]

hmm = CategoricalHMM.load(cfg["paths"]["models"] / "hmm_best.npz")
df_all = pd.read_parquet(cfg["paths"]["processed"] / "runs.parquet")
L = hc["max_len"] or 10**9
mc = MarkovChain(len(SYMBOLS), pseudocount=hc["pseudocount"]).fit(
    [np.asarray(s[:L]) for s in df_all[df_all.split == "hmm_train"].symbols])
mc.save(cfg["paths"]["models"] / "markov.npz")
print(f"HMM K={hmm.n_states}; sticky states (stay >= 0.9): "
      f"{', '.join(f'S{k}' for k in sticky_states(hmm))}")

df = df_all[df_all.split.isin(["clf_train", args.eval_split])].reset_index(drop=True)

HMM_NOW = hmm_feature_names(hmm.n_states)
HMM_MEM = hmm_memory_feature_names(hmm.n_states)
FEATURE_SETS = {
    "context_only": CONTEXT_FEATURES,
    "behavior": BEHAVIOR_FEATURES + CONTEXT_FEATURES,
    "markov": MARKOV_FEATURES + CONTEXT_FEATURES,
    "hmm_snapshot": HMM_NOW + CONTEXT_FEATURES,
    "hmm": HMM_NOW + HMM_MEM + CONTEXT_FEATURES,
    "markov+behavior": MARKOV_FEATURES + BEHAVIOR_FEATURES + CONTEXT_FEATURES,
    "hmm+behavior": HMM_NOW + HMM_MEM + BEHAVIOR_FEATURES + CONTEXT_FEATURES,
}
ALL_COLS = sorted(set(sum(FEATURE_SETS.values(), [])))

rows, preds = [], []
for t in ec["prefixes"]:
    tab = build_prefix_table(df, hmm, t, mc)
    tr, ev = tab[tab.split == "clf_train"], tab[tab.split == args.eval_split]
    if tr.target.nunique() < 2 or ev.target.nunique() < 2:
        print(f"t={t}: not enough runs of both classes, skipping")
        continue
    if ec["normalize_within_model"]:
        tr, ev = normalize_within_model(tr, [ev], ALL_COLS)
    y_tr, y_ev = ~tr.target.to_numpy(), ~ev.target.to_numpy()  # positive class = FAILURE
    for name, cols in FEATURE_SETS.items():
        clf = LogisticRegression(C=ec["C"], max_iter=5000, class_weight="balanced")
        clf.fit(tr[cols].to_numpy(), y_tr)
        p = clf.predict_proba(ev[cols].to_numpy())[:, 1]
        rows.append({"t": t, "features": name, "n_train": len(tr), "n_eval": len(ev),
                     "fail_rate_eval": y_ev.mean(), "auroc": roc_auc_score(y_ev, p),
                     "auprc": average_precision_score(y_ev, p)})
        preds.append(pd.DataFrame({"t": t, "features": name, "run_id": ev.run_id.to_numpy(),
                                   "instance_id": ev.instance_id.to_numpy(),
                                   "failed": y_ev, "p_fail": p}))
        print(f"t={t:3d}  {name:<16} AUROC={rows[-1]['auroc']:.3f}  "
              f"AUPRC={rows[-1]['auprc']:.3f}  (n_eval={len(ev)}, fail rate={y_ev.mean():.2f})")

out = pd.DataFrame(rows)
out.to_csv(res / f"early_prediction_{args.eval_split}.csv", index=False)
pd.concat(preds).to_parquet(res / f"early_predictions_{args.eval_split}.parquet", index=False)
plot_auroc(out, res / "figures", args.eval_split)
print(f"\nNext: python scripts/05b_bootstrap_ci.py --eval-split {args.eval_split}")
