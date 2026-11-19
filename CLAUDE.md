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
- Current splits (issue-grouped, stratified by solve rate): hmm_train 27,016 / clf_train
  28,326 / val 12,001 / test 12,586 runs (val and test have 538 issues each).
- `exit_status` leaks the outcome. **Never use it as a feature**; it may be used only as a
  weak label for failure *type*.

## Hard rules (don't break these)

1. **Don't touch `test`** until the final report run (`05_early_prediction.py
   --eval-split test`). Make every decision on `val`, or on CV within the training splits.
2. Prediction features at prefix *t* use **only steps 1..t** and **forward filtering**.
   Viterbi and smoothing are for interpretation only.
3. At prefix *t*, score only runs with `n_steps > t`.
4. Never use the acting model's name as a feature. Z-score features within each model
   instead.
5. **Every parser rule change needs a test** in `tests/test_parsing.py`. Explain any
   change to symbols or features in a `dev_docs/` entry.
6. Splits are by `instance_id`. No issue may appear in two splits.

## Repo layout

```
configs/default.yaml        every setting (shards: null = all 12; K grid; prefixes; C)
src/hmm_agents/
  parsing.py                trajectory -> Step(action, error, command, files, flags) -> 12 symbols
  data.py                   download shards; build runs table (one row per run, per-step lists)
  splits.py                 make_splits (recomputed on every preprocess; NOT frozen yet)
  hmm.py                    CategoricalHMM from scratch (Baum-Welch, filter, smooth, viterbi, BIC)
  features.py               prefix behaviour features, HMM features, z-scoring within model
  viz.py                    figures
scripts/01..05_*.py         download -> preprocess -> train HMM -> interpret -> early prediction
scripts/validate_parser.py  writes docs/parser_validation.md (20-run sheet to check by hand)
scripts/experiments/        one-off experiments (expNN_*.py), output to results/experiments/
tests/                      pytest; HMM checked against brute force and hmmlearn; parser cases
dev_docs/                   numbered design log (00 intro, 01 initial setup, 02 parser revamp, …)
data/ models/ results/      generated, git-ignored
```

Run things with `.venv/bin/python` (Python 3.14 venv, package installed with `pip install -e .`).
`pytest` runs 71 tests in about 4 s. `02_preprocess.py` on all shards takes about 2 min.

## Vocabulary

Actions: `inspect, edit, test, submit, other, idle` × `ok/err` = 12 symbols. `idle` was
appended last, so the ids of the original 10 symbols are unchanged.
Per-step flags in `runs.parquet`: `no_match` (empty search, still counted as an error),
`success_msg` (a script claimed success), `test_passed` (a suite passed),
`viewed_files`, `edited_files`.
`any_test_passed` feature = `test_passed OR success_msg`.
Rationale and examples: `dev_docs/02_parser_revamp.md`.

## Status (2026-11-18)

Done:
- Initial pipeline (01–05), HMM verified by tests. (`dev_docs/01_init_setup.md`)
- Parser audited across the dataset and by hand (145/150 steps correct), with fixes:
  chained commands, repo CLI = test, full-path tools, timeouts and bash errors = err, new
  `idle` action, `no_match`/`success_msg` flags. (`dev_docs/02_parser_revamp.md`)
- Switched to all 12 shards. `data/processed/runs.parquet` was rebuilt with the final parser.
- exp01 settled two parser decisions (empty search = error; "passed" = suite OR success
  message). Neither affects prediction.

Not done / stale:
- `models/` and `results/` were deleted. Steps 03–05 have **not** been re-run on the new
  data and parser. `results/experiments/exp01_*` is current.
- The 2-shard results in `01_init_setup.md` are historical only.
- `docs/parser_validation.md` has been regenerated, but teammates haven't marked it yet.

## Next steps (in order)

1. **Freeze splits.** Assign issue → split once from metadata only (`instance_id`,
   `target`; no trajectory parsing needed). Save to a committed `data/splits.csv` (or
   `configs/splits.csv`), and make preprocess look splits up there instead of recomputing.
   Make the test split require an explicit `--final` flag.
2. **Evaluation harness** (`src/hmm_agents/evaluate.py`). Input: predictions
   `(run_id, t, p_fail)`. Output:
   - AUROC and AUPRC (also with success as the positive class) per t, with **issue-level
     bootstrap CIs**;
   - a compute-saved vs. successes-lost curve;
   - calibration (Brier);
   - two cohorts: all runs still going at t, and a fixed cohort (n_steps > 30);
   - a "still running at t" / length baseline.
   Each experiment writes `results/<exp>/{config.yaml, predictions.parquet, metrics.csv}`.
   Add a `compare.py`.
3. **Model interface + registry.** `FailurePredictor` with `fit(train_runs, y)`,
   `predict_proba(runs, t)` (causal), and an optional `explain(run, t)`. Port the current
   code into `HMMLogReg` and `BehaviorLogReg`. Add baselines: symbol n-gram + LR, and a
   length/"still running" baseline. **The baseline to beat is BehaviorLogReg**, not the HMM.
4. **Speed.** `features.behavior_features` loops with `iterrows`. Vectorize it, or compute
   every prefix length in one pass, before running on 80k runs × many t.
5. **Revisit the HMM.** Extend the K grid (val log-likelihood was still rising at K=8);
   check state stability across seeds; consider richer HMM features (dwell time, number of
   switches, success-vs-failure HMM contrast).
6. **Explanation evaluation.** Hand-label failure reasons for about 50 failed runs. Check
   how states/explanations line up with the labels and with `exit_status`, and use the
   `no_match` and idle signals.
7. Final: one run on `test`.

## Gotchas

- `pkill -f <pattern>` from a Bash tool call can kill the calling shell itself (its
  command line contains the pattern). Stop background tasks another way.
- Changing `data.shards` reshuffles splits until step 1 above is done.
- The HMM symbol count comes from `len(SYMBOLS)`. Models saved with 10 symbols cannot be
  loaded against the current 12-symbol data.
