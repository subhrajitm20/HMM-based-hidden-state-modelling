"""Step 5: early failure prediction from the first t steps.

For each prefix length t: forward-filtered HMM state probabilities + behavior
features -> logistic regression (trained on clf_train), evaluated on val/test.
Several feature sets are compared so we can tell whether the HMM adds anything.

Every feature set is written to one predictions table and scored by the shared
evaluation harness (src/hmm_agents/evaluate.py).

Outputs: results/<exp>/<split>/{config.yaml, predictions.parquet, metrics.csv,
         tradeoff.csv, paired.csv, coefficients.csv, auroc_vs_t.png}
"""
import argparse
import datetime
import getpass
import subprocess

import pandas as pd
import yaml
from sklearn.linear_model import LogisticRegression

from hmm_agents.config import ROOT, load_config
from hmm_agents.evaluate import (evaluate_experiment, paired_diff, print_report,
                                 training_repos)
from hmm_agents.features import (BEHAVIOR_FEATURES, CONTEXT_FEATURES, build_prefix_table,
                                 hmm_history_names,
                                 hmm_feature_names, normalize_within_model)
from hmm_agents.hmm import CategoricalHMM
from hmm_agents.viz import plot_auroc

ap = argparse.ArgumentParser()
ap.add_argument("--config", default=None)
ap.add_argument("--eval-split", default="val", choices=["val", "test"],
                help="use 'test' only once, for the final report (needs --final)")
ap.add_argument("--exp", default="baseline",
                help="experiment name; outputs go to results/<exp>/<eval-split>/")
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
HIST_F = hmm_history_names(hmm.n_states)  # trap-history features (dev_docs/08)
FEATURE_SETS = {
    "context_only": CONTEXT_FEATURES,
    "behavior": BEHAVIOR_FEATURES + CONTEXT_FEATURES,
    "hmm": HMM_F + CONTEXT_FEATURES,
    "hmm+behavior": HMM_F + BEHAVIOR_FEATURES + CONTEXT_FEATURES,
    "hmm_hist": HMM_F + HIST_F + CONTEXT_FEATURES,
    "hmm_hist+behavior": HMM_F + HIST_F + BEHAVIOR_FEATURES + CONTEXT_FEATURES,
}
ALL_COLS = sorted(set(sum(FEATURE_SETS.values(), [])))

exp_dir = cfg["paths"]["results"] / args.exp / args.eval_split
exp_dir.mkdir(parents=True, exist_ok=True)
with open(exp_dir / "config.yaml", "w", encoding="utf-8") as f:
    yaml.safe_dump({**{k: v for k, v in cfg.items() if k != "paths"},
                    "hmm_K": hmm.n_states, "eval_split": args.eval_split,
                    "feature_sets": FEATURE_SETS}, f, sort_keys=False)

preds, coefs = [], []
for t in ec["prefixes"]:
    tab = build_prefix_table(df, hmm, t)
    tr, ev = tab[tab.split == "clf_train"], tab[tab.split == args.eval_split]
    if tr.target.nunique() < 2 or ev.target.nunique() < 2:
        print(f"t={t}: not enough runs of both classes, skipping")
        continue
    if ec["normalize_within_model"]:
        tr, ev = normalize_within_model(tr, [ev], ALL_COLS)
    y_tr = ~tr.target.to_numpy()  # positive class = FAILURE
    for name, cols in FEATURE_SETS.items():
        clf = LogisticRegression(C=ec["C"], max_iter=2000, class_weight=ec["class_weight"])
        clf.fit(tr[cols].to_numpy(), y_tr)
        # coefficients on z-scored features (per-model z-scores), for interpretation
        coefs.append(pd.DataFrame({"method": name, "t": t, "feature": cols,
                                   "coef": clf.coef_[0]}))
        preds.append(pd.DataFrame({
            "method": name, "run_id": ev.run_id.to_numpy(),
            "instance_id": ev.instance_id.to_numpy(), "t": t,
            "p_fail": clf.predict_proba(ev[cols].to_numpy())[:, 1],
            "fail": ~ev.target.to_numpy(), "n_steps": ev.n_steps.to_numpy()}))
    print(f"t={t:3d}  scored {len(ev):,} runs x {len(FEATURE_SETS)} feature sets")

pred = pd.concat(preds, ignore_index=True)
pred.to_parquet(exp_dir / "predictions.parquet", index=False)
pd.concat(coefs, ignore_index=True).to_csv(exp_dir / "coefficients.csv", index=False)

# ---- identical evaluation for every method (src/hmm_agents/evaluate.py) ----
ev_cfg = cfg["eval"]
split_file = ROOT / cfg["split"]["file"]
print(f"\nBootstrapping {ev_cfg['n_boot']} issue resamples ...")
metrics, trade = evaluate_experiment(exp_dir, split_file, ev_cfg["n_boot"], cfg["seed"],
                                     ev_cfg["fixed_min_steps"], ev_cfg["stop_fracs"])
seen = training_repos(split_file)
paired = pd.concat([paired_diff(pred, a, b, ev_cfg["n_boot"], cfg["seed"],
                                ev_cfg["fixed_min_steps"], seen)
                    for a, b in ev_cfg["paired"]], ignore_index=True)
paired.to_csv(exp_dir / "paired.csv", index=False)

print_report(metrics, trade, paired)
plot_auroc(metrics, exp_dir, args.eval_split)
print(f"\nWrote {exp_dir}/{{config.yaml, predictions.parquet, metrics.csv, tradeoff.csv, "
      "paired.csv, coefficients.csv, auroc_vs_t.png}")
