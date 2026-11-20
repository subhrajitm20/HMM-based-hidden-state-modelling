# CLAUDE.md — HMM-based hidden state modelling of AI coding agents

CSE 250A course project. Read this first, then `dev_docs/` in numeric order for detail.

## Goal

Predict **early** (from the first *t* steps) that an AI coding agent's run will **fail**,
using only its behaviour, and **explain why**: name the behavioural pattern behind the
failure, so the explanation helps catch future failures. The HMM is the first baseline.
More models will follow (HSMM, IO-HMM, GRU/transformer, …), so the pipeline must let
models be swapped while evaluation stays identical.

- Proposal: `CSE250A Project Proposal.pdf`
- Project intro: `dev_docs/00_intro.md`

## Data facts (all 12 shards, current parser)

- `nebius/SWE-agent-trajectories`: **79,929 runs, 3,591 issues, 16.8% solved**, about 22
  runs per issue, median 17 steps.
- Acting models: **only** `swe-agent-llama-70b` (93%), `-8b`, `-405b`. A
  held-out-acting-model evaluation is therefore impossible.
- Splits are **frozen** in the committed `configs/splits.csv` (issue-grouped, stratified by
  solve rate, built once from raw metadata of all 12 shards): hmm_train 1,257 / clf_train
  1,256 / val 539 / test 539 issues. About 74% of val/test issues come from a repository
  that also appears in training (see `dev_docs/04_frozen_splits.md`).
- `exit_status` leaks the outcome. **Never use it as a feature**; it may be used only as a
  weak label for failure *type*.

## Hard rules (don't break these)

1. **Don't touch `test`** until the final report run (`05_early_prediction.py
   --eval-split test --final`). Make every decision on `val`, or on CV within the training splits.
2. Prediction features at prefix *t* use **only steps 1..t** and **forward filtering**.
   Viterbi and smoothing are for interpretation only.
3. At prefix *t*, score only runs with `n_steps > t`.
4. Never use the acting model's name as a feature. Z-score features within each model
   instead.
5. **Every parser rule change needs a test** in `tests/test_parsing.py`. Explain any
   change to symbols or features in a `dev_docs/` entry.
6. Splits are by `instance_id` and **frozen** in `configs/splits.csv`. Never regenerate it
   (`00_make_splits.py --force`) without a dev_docs entry: it invalidates every saved
   model and result. Scoring `test` needs `--final` and is logged to `logs/test_access.log`.
7. Never use the repository name as a *feature* (the parser may use it to recognise the
   repo's own CLI as `test`; that is parsing, not a feature).

## Repo layout

```
configs/default.yaml        every setting (shards: null = all 12; K grid; prefixes; C)
src/hmm_agents/
  parsing.py                trajectory -> Step(action, error, command, files, flags) -> 12 symbols
  data.py                   download shards; build runs table (one row per run, per-step lists)
  splits.py                 frozen split table: build (00), lookup + hash fallback (02)
  hmm.py                    CategoricalHMM from scratch (Baum-Welch, filter, smooth, viterbi, BIC)
  features.py               prefix behaviour features, HMM features, z-scoring within model
  evaluate.py               model-agnostic harness: predictions table -> metrics with
                            issue-bootstrap CIs, cohorts, paired diffs, stopping trade-off
  viz.py                    figures
scripts/00_make_splits.py   run ONCE: writes configs/splits.csv (refuses to overwrite)
scripts/01..05_*.py         download -> preprocess -> train HMM -> interpret -> early prediction
configs/splits.csv          committed frozen issue -> split table
logs/test_access.log        committed record of every test-split evaluation
scripts/compare.py          paired comparison of any two <exp_dir>:<method>
scripts/validate_parser.py  writes docs/parser_validation.md (20-run sheet to check by hand)
scripts/experiments/        one-off experiments (expNN_*.py), output to results/experiments/
tests/                      pytest; HMM checked against brute force and hmmlearn; parser cases
dev_docs/                   numbered design log (00 intro, 01 setup, 02 parser, 03 first run, 04 frozen splits, 05 baseline, 06 eval harness, 07 calibration + restarts, 08 trap history, …)
data/ models/ results/      generated, git-ignored; experiments in results/<exp>/<split>/
```

Run things with `.venv/bin/python` (Python 3.14 venv, package installed with `pip install -e .`).
`pytest` runs 86 tests in about 4 s. `02_preprocess.py` on all shards takes about 2 min.

## Vocabulary

Actions: `inspect, edit, test, submit, other, idle` × `ok/err` = 12 symbols. `idle` was
appended last, so the ids of the original 10 symbols are unchanged.
Per-step flags in `runs.parquet`: `no_match` (empty search, still counted as an error),
`success_msg` (a script claimed success), `test_passed` (a suite passed),
`viewed_files`, `edited_files`.
`any_test_passed` feature = `test_passed OR success_msg`.
Rationale and examples: `dev_docs/02_parser_revamp.md`.

## Status (2026-11-19)

Done:
- Initial pipeline (01–05), HMM verified by tests. (`dev_docs/01_init_setup.md`)
- Parser audited across the dataset and by hand (145/150 steps correct), with fixes:
  chained commands, repo CLI = test, full-path tools, timeouts and bash errors = err, new
  `idle` action, `no_match`/`success_msg` flags. (`dev_docs/02_parser_revamp.md`)
- Splits frozen in `configs/splits.csv`, test locked behind `--final`, stable `run_id`
  (`dev_docs/04_frozen_splits.md`).
- Evaluation harness (`dev_docs/06_evaluation_harness.md`): issue-bootstrap CIs, paired
  differences, cohorts (alive / fixed / seen_repo / unseen_repo), success-positive
  AUPRC, Brier, stopping trade-off. 05 writes `results/<exp>/<split>/`.
  **First results** (`results/baseline/val/`):
  - hmm+behaviour − behaviour AUROC = +0.003 [−0.010, +0.018] at t=10, and the CI
    includes 0 at every t, so **the current HMM features add nothing measurable**;
  - behaviour beats context by +0.12 to +0.18 from t ≥ 10, but not significantly at
    t ≤ 5;
  - no repository leakage (unseen-repo AUROC ≥ seen);
  - HMM-alone *drops* on the fixed long-run cohort (t 3→15: .66→.59), so it forgets trap
    history;
  - Brier is worse than the prior everywhere (balanced class weights → miscalibrated).
- Fixes (`dev_docs/07_calibration_and_restarts.md`), **new reference =
  `results/restarts10/val/`**:
  - calibrated LR (`class_weight: null`): Brier now ≤ prior (skill only 0–4%), AUROC
    unchanged;
  - `n_init: 10`: K=8 val LL −1.112 (best so far), but only 1/10 restarts reach the
    optimum at K=6 and K=8, so EM is fragile;
  - better LL gave no AUROC gain;
  - the 3 traps (broken-edit loop, lost searching, can't run) have appeared in all 3
    fits.
- **Trap-history features** (`dev_docs/08`), **new best = `hmm_hist+behavior` in
  `results/trap_features/val/`**:
  - +0.018 / +0.023 / +0.022 / +0.043 AUROC over behaviour at t=5/10/15/30, paired CI > 0,
    so **the HMM now adds predictive value**;
  - `hmm_hist` alone ≥ behaviour;
  - the fixed-cohort decline is fixed;
  - stopping 10% at t=10 loses 2.3% of successes (vs 3.4%) and saves 18% of compute;
  - caveat: correlated history features make individual coefficients unstable.
- Switched to all 12 shards. `data/processed/runs.parquet` was rebuilt with the final parser.
- exp01 settled two parser decisions (empty search = error; "passed" = suite OR success
  message). Neither affects prediction.

- First full run of 03–05 (`dev_docs/03_first_full_run.md`, old splits, superseded).
- **Reference baseline on frozen splits** (`dev_docs/05_frozen_baseline.md`):
  - K=8 (top of grid). EM found a worse optimum than the 03 run (val LL −1.194 vs
    −1.121), so **HMM fits are unstable with n_init=3**.
  - Failure traps **reproduced across both fits**: broken-edit loop (6% success if
    entered), lost searching (4%), can't run (8%), plus a new **idle** trap (3%, 0.5% of
    runs). Median entry at step 5–11; 57–69% end in `exit_context`.
  - Val AUROC: behaviour 0.59→0.71 (t=3→30), HMM 0.59→0.67, hmm+behaviour −0.001…+0.014
    over behaviour (no CIs yet).

Not done / caveats:
- State ids differ between fits; match states by their emissions, not their numbers.
  State ids (S0–S7) are specific to `models/hmm_best.npz` and change whenever the HMM is
  refit.
- The 2-shard results in `01_init_setup.md` are historical only.
- `docs/parser_validation.md` has been regenerated, but teammates haven't marked it yet.

## Next steps (in order)

1. ~~Freeze splits~~ and re-run the baseline (done, `dev_docs/04`, `05`).
2. ~~**Evaluation harness**~~ (done, `dev_docs/06_evaluation_harness.md`). Original spec, for reference. Input: predictions
   `(run_id, t, p_fail)`. Output:
   - AUROC and AUPRC (also with success as the positive class) per t, with **issue-level
     bootstrap CIs**, plus a **paired** bootstrap for differences between two methods;
   - a compute-saved vs. successes-lost curve;
   - calibration (Brier);
   - two cohorts: all runs still going at t, and a fixed cohort (n_steps > 30);
   - a "still running at t" / length baseline;
   - a **seen-repo vs unseen-repo** breakdown on val (140 of 539 val issues come from
     repositories absent from training) to measure repository leakage.
   Join predictions on `run_id`, which is now stable across rebuilds.
   Each experiment writes `results/<exp>/{config.yaml, predictions.parquet, metrics.csv}`.
   Add a `compare.py`.
3. **Model interface + registry.** `FailurePredictor` with `fit(train_runs, y)`,
   `predict_proba(runs, t)` (causal), and an optional `explain(run, t)`. Port the current
   code into `HMMLogReg` and `BehaviorLogReg`. Add baselines: symbol n-gram + LR, and a
   length/"still running" baseline. **The baseline to beat is now `hmm_hist+behavior`** (dev_docs/08).
4. **Speed.** `features.behavior_features` loops with `iterrows`. Vectorize it, or compute
   every prefix length in one pass, before running on 80k runs × many t.
5. **Revisit the HMM** (now the top item: harness done, HMM features add nothing yet).
   **Trap-history features: done and they work** (`dev_docs/08`). Follow-ups: one
   feature per state / L1 for clean explanations; ablation of history groups;
   LightGBM on the same features. Original note: (fixed-cohort evidence, dev_docs/06): entered trap k by
   t, steps in trap k so far, current dwell, max trap posterior so far, all causal from
   filtered posteriors; run as `--exp trap_features` and `compare.py` against `restarts10`.
   (Calibration fixed and `n_init` 10 done, dev_docs/07. EM finds the K≥6 optimum in only
   1/10 restarts, so improve init (k-means / state splitting) before extending K.) Raise `n_init` (the K=8 fit is unstable, see dev_docs/05) and
   report val-LL spread across restarts; match states across seeds. Extend the K grid (val log-likelihood and BIC still improving at
   K=8); check state stability across seeds. Try **trap-based causal features**: has the
   run entered trap k by step t, steps spent in trap k so far, current dwell time (all
   from filtered posteriors). Also consider a success-vs-failure HMM contrast.
6. **Explanation evaluation.** Hand-label failure reasons for about 50 failed runs. Check
   how states/explanations line up with the labels and with `exit_status`, and use the
   `no_match` and idle signals.
7. **Stronger models** (after the harness), each a `FailurePredictor`:
   - LightGBM on behaviour + HMM features, with SHAP (fastest way to beat BehaviorLogReg);
   - HMM upgrades: multi-feature emissions, HSMM / sticky HDP-HMM, class-conditional HMMs,
     SLDS (the interpretable state-space model);
   - discrete-time hazard model (natural for "fail by step t");
   - hybrids that keep the HMM's discrete states but learn with a network: a neural
     HMM (GRU-parameterised transitions/emissions, still K nameable states), or a GRU
     predictor with HMM-state explanations / a discrete-bottleneck GRU;
   - GRU (or Mamba) as the black-box accuracy ceiling.
8. Final: one run on `test` (`05_early_prediction.py --eval-split test --final`).

## Evaluating a model (the contract)

Any model writes a predictions table `method, run_id, instance_id, t, p_fail, fail,
n_steps` (only runs with n_steps > t) to `results/<exp>/<split>/predictions.parquet`;
`evaluate.evaluate_experiment` / `print_report` / `paired_diff` do the rest. Claims of
"A beats B" need the **paired** CI (`scripts/compare.py` or `paired.csv`) to exclude 0.
LRs used `class_weight="balanced"` up to dev_docs/06 (Brier worse than prior); now
`early.class_weight: null` (calibrated), dev_docs/07.

## Gotchas

- `pkill -f <pattern>` from a Bash tool call can kill the calling shell itself (its
  command line contains the pattern). Stop background tasks another way.
- Splits no longer depend on `data.shards`, parser rules or `min_steps`. Issues missing
  from `configs/splits.csv` get a deterministic hash split (02 prints a warning).
- `run_id` = shard × 100,000 + row index in the raw shard (stable across rebuilds).
- The HMM symbol count comes from `len(SYMBOLS)`. Models saved with 10 symbols cannot be
  loaded against the current 12-symbol data.
