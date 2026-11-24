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
- Plain-language progress overview (for newcomers; keep it current): `docs/PROGRESS.md`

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

1. **Don't touch `test`** until the final report run (`run_experiment.py <exp> --mode
   test --final`). Make every decision on `val`, or on CV within the training splits.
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
  hmm.py                    CategoricalHMM from scratch (Baum-Welch, filter, smooth, viterbi, BIC);
                            PhaseHMM (explicit durations via Coxian phases = HSMM approximation)
  lds.py                    Gaussian linear dynamical system (Kalman filter, RTS smoother, EM)
  features.py               prefix feature groups: behaviour, HMM, trap history, n-grams
  encoding.py               shared per-step numeric encoder (19-D) for sequence models
  models/                   FailurePredictor contract (base.py), registry, FeatureLR (all
                            current models: LR/trees, per-t/landmark, feature groups incl.
                            HMM variants, LDS); generative.py = cross-fitted Markov / class-HMM;
                            neural.py = GRU / MLP, optionally fed HMM + Kalman filter beliefs
                            (torch, optional dependency; dev_docs/15)
  runner.py                 protocol runner: cv / val / test, leakage check, provenance
  evaluate.py               model-agnostic harness: predictions table -> metrics with
                            issue-bootstrap CIs, cohorts, paired diffs, stopping trade-off
  state_match.py            compare HMM fits by their states: distinctness (rare / duplicate
                            modes), cross-fit matching (ported from parallel_dev; dev_docs/16)
  viz.py                    figures
scripts/00_make_splits.py   run ONCE: writes configs/splits.csv (refuses to overwrite)
scripts/01..04_*.py         download -> preprocess -> train HMM -> interpret (03/04: HMM
                            interpretation only; 03 picks K on val, replaced in item 8)
configs/splits.csv          committed frozen issue -> split table
logs/test_access.log        committed record of every test-split evaluation
scripts/run_experiment.py   THE way to produce results: <exp.yaml> --mode cv|val|test
configs/experiments/        experiment files (models, pre-declared claim, paired comparisons)
configs/folds.csv           committed frozen 5-fold CV assignment of train issues (00b_make_folds.py)
scripts/compare.py          paired comparison of any two <exp_dir>:<method>
scripts/validate_parser.py  writes docs/parser_validation.md (20-run sheet to check by hand)
scripts/experiments/        one-off experiments (expNN_*.py), output to results/experiments/
tests/                      pytest; HMM checked against brute force and hmmlearn; parser cases
dev_docs/                   numbered design log (00 intro, 01 setup, 02 parser, 03 first run, 04 frozen splits, 05 baseline, 06 eval harness, 07 calibration + restarts, 08 trap history, 09 model interface + runner, 10 CV confirmation, 11 readiness, 12 HMM vs n-gram, 13 within-issue AUROC, 14 model zoo, 15 neural models, 16 parallel_dev integration, …)
docs/EXPERIMENT_LOG.md      index of every experiment run + outcome (add a row for each run)
archive/parallel_dev/       frozen, runnable snapshot of the parallel_dev branch (E0-E7: 10-symbol
                            parser, K = 14, val-based; exploratory). Own package: run with
                            PYTHONPATH=archive/parallel_dev/src, never pip install it (README)
logs/experiment_runs.log    written by the runner: one line per scored run (committed)
data/ models/ results/      generated, git-ignored; experiments in results/<exp>/<split>/
```

Run things with `.venv/bin/python` (Python 3.14 venv, package installed with `pip install -e .`).
`pytest` runs 131 tests in about 15 s (`tests/` only; `test_neural.py` needs torch). `02_preprocess.py` on all shards takes about 2 min.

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
- **Protocol CV re-confirmation** (`dev_docs/10`, `results/confirm_trap_features/cv/`):
  `hmm_hist+behavior` beats `behavior` at t=10 (+0.014 [+0.001, +0.027]), but
  **`ngram+behavior` is as good or better** (−0.022 at t=20 for the HMM). The HMM's
  predictive gain is matched by bigram counts (data-budget caveat: the n-gram LR gets 2×
  the data). CV pooling bug fixed (AUROC within folds).
  **Val confirmation** (once, logged): primary +0.021 [+0.006, +0.036]; hmm_hist+beh vs
  ngram+beh a tie at every t. Item 7 closed.
- **HMM vs n-gram diagnostics** (`dev_docs/12`, CV): the n-gram edge was the data budget
  (2× data: +0.034 at t=30). At equal data, HMM ≈ n-gram at t ≤ 20 and better at t=5/30.
  HMM features subsume n-grams; trigrams don't help. Next: give the HMM model the full
  data (7c).
- **Within-issue AUROC** (`dev_docs/13`): harness metric `auroc_wi` (pairs of runs of
  the same issue only) and reference row `oracle:issue_difficulty`. At t=10 all models ≈
  0.59 within issue (vs 0.66–0.68 pooled), and the HMM's pooled gain over behaviour is
  issue-level (within-issue −0.010 [−0.027, +0.007]). At t=30 sequence features gain
  about +0.04 within issue (CI includes 0). Report both numbers for every comparison.
- **Readiness for new models** (`dev_docs/11`): seeds, tuning grids, grouped holdout,
  saved models, shared step encoder, end-to-end runner test; legacy `05` retired.
  Refactored runner reproduces previous CV predictions bit-for-bit.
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

## Next steps

**The to-do list is `docs/CHECKLIST.md`.** Work it top to bottom and tick items there; don't
keep a second list here. Current item: **Phase 4 model comparison** (`dev_docs/14`; `zoo_classifiers.yaml`,
`zoo_hmm_family.yaml`). 7c done: `hmm_data: all` is the HMM reference
(`hmm_hist+behavior_all`). 7b done (`dev_docs/12`); readiness R0–R5, R7 done (`dev_docs/11`); R6
(environment) is the user's.
**All work follows `docs/PROTOCOL.md`** (signed off): develop by CV inside train, val only
for pre-declared confirmations (logged), test once.
Principle: make the comparison correct before making the models better. The HMM is the
main baseline that later models (LightGBM, hazard, HSMM, GRU, neural HMM) will be compared
against.

Key context for upcoming items:
- The baselines to beat are **`ngram+behavior` and `hmm_hist+behavior`** (`dev_docs/10`,
  `12`). Any new model must beat the n-gram baseline, not just behaviour features. Compare
  at **equal data budgets** (the HMM model's LR currently sees half the train runs).
- In CV mode, AUROC is computed within folds (pooled out-of-fold AUROC is biased by
  fold-specific intercepts). Use `--rescore` to re-score saved predictions. CV
  `predictions.parquet` has no `fold` column: attach it (`load_folds`) before scoring by
  hand, or the AUROC is the biased pooled one.
- Pooled AUROC mostly measures issue difficulty. Always also look at `auroc_wi`
  (`dev_docs/13`).
- Course plan (2026-11-20): compare many models under one protocol (checklist Phase 4).
- K=8 wins only because it is the grid maximum. EM finds the K ≥ 6 optimum in 1/10
  restarts (`dev_docs/07`, `docs/PROGRESS.md` Q2).
- Don't fit separate HMMs for successful and failing runs (their states aren't
  comparable). Use shared emissions with class-specific transitions instead.

## Evaluating a model (the contract)

New models: subclass `models.base.FailurePredictor` (fit / predict_proba on
`prefix_view(runs, t)`), register it in `models/__init__.py`, list it in an experiment
file, and run it with `scripts/run_experiment.py`. The runner enforces the data budget and
the leakage check (`dev_docs/09`). Sequence models use the shared step encoder
(`encoding.py`) and `group_holdout` for early stopping; set `stochastic = True` if the fit
depends on the seed; add `seeds:` and optional `grid:` (≤ 20 configs, tuned in CV, reused in
val/test). How-to and the design note on categorical observations for Kalman/SLDS:
`dev_docs/11`.

**Log every experiment** you run (including inconclusive ones) as a row in
`docs/EXPERIMENT_LOG.md`: question, outcome, and the `dev_docs` entry with the details.

Any model writes a predictions table `method, run_id, instance_id, t, p_fail, fail,
n_steps` (only runs with n_steps > t) to `results/<exp>/<split>/predictions.parquet`;
`evaluate.evaluate_experiment` / `print_report` / `paired_diff` do the rest. Claims of
"A beats B" need the **paired** CI (`scripts/compare.py` or `paired.csv`) to exclude 0
at the primary endpoint (t=10; `docs/PROTOCOL.md` §5).
LRs used `class_weight="balanced"` up to dev_docs/06 (Brier worse than prior); now the
FeatureLR default is `class_weight: null` (calibrated), dev_docs/07.

## Gotchas

- **Windows is case-insensitive:** `archive/parallel_dev/docs/experiment_log.md` must never be
  checked out as `docs/experiment_log.md`; that is the same file as `docs/EXPERIMENT_LOG.md`.

- **Memory: the machine has 14 GB, and each experiment process needs ~1–3 GB.** Running
  ~18 at once triggered the OOM killer and crashed the machine (2026-11-22; earlier
  "machine stopped" events were very likely the same). Run batches through
  `scripts/run_queue.py` (starts a job only if < N running and MemAvailable ≥ threshold).
  `scripts/prefit_cache.py` fills `models/cache/` in parallel, loading only needed columns.
- Long CV runs: launch detached (`setsid nohup .venv/bin/python -u scripts/run_experiment.py …
  > log 2>&1 &`). Finished (model, seed) results are checkpointed in
  `results/<exp>/cv/checkpoints/`, so re-running the same command resumes. Any source edit
  invalidates the checkpoints.
- `pkill -f <pattern>` from a Bash tool call can kill the calling shell itself (its
  command line contains the pattern). Stop background tasks another way.
- Splits no longer depend on `data.shards`, parser rules or `min_steps`. Issues missing
  from `configs/splits.csv` get a deterministic hash split (02 prints a warning).
- `run_id` = shard × 100,000 + row index in the raw shard (stable across rebuilds).
- The HMM symbol count comes from `len(SYMBOLS)`. Models saved with 10 symbols cannot be
  loaded against the current 12-symbol data.
