# Evaluation protocol

*Status: **signed off 2026-11-19.** Changing this file
needs a `dev_docs` entry saying why.*

These rules apply to **every** model: the HMM baselines and every later model (LightGBM,
hazard, HSMM, GRU, neural HMM). The aim is that "model A beats model B" is a fair
comparison and not an artefact of data, tuning effort, or how often someone looked at val.

## 1. Task

- **Input:** the first *t* steps of a run (symbols plus per-step parsed fields), plus
  issue context (issue length). Nothing else: no acting-model name, no `exit_status`, no
  repository identity as a feature.
- **Output:** `p_fail` = P(run fails | steps 1..t).
- **Prefix lengths:** t ∈ {3, 5, 10, 15, 20, 30}.
- **Scored runs:** those with `n_steps > t` (the run is still going at t).

## 2. Data roles

| split | issues | role |
|---|---|---|
| **train** = `hmm_train ∪ clf_train` | 2,513 | everything a model learns from, including all tuning |
| `val` | 539 | **confirmation** of finished candidates (§4) |
| `test` | 539 | once, at the end (§6) |

- **Equal data budget.** Every model receives the *same* train set (55k runs). How it
  divides that internally is part of the model:
  - The HMM pipelines currently fit the HMM on `hmm_train` and the classifier on
    `clf_train`. That's a legitimate design choice, but it means each part sees half the
    data. Cross-fitting (fit the HMM on folds and give the classifier out-of-fold features,
    using all train runs) is an allowed improvement.
  - A model must never see val or test data during `fit`.
- **Splits are frozen** (`configs/splits.csv`) and grouped by issue.

## 3. Development: cross-validation inside train

**All development decisions are made by cross-validation on train, never on val.** That
covers features, hyperparameters, K, regularisation, architecture and early stopping.

- **Folds:** 5-fold `GroupKFold` by `instance_id`, stratified by issue solve rate, with a
  fixed seed. The fold assignment is frozen alongside the splits.
- **Scoring:** CV predictions are scored by the same harness (out-of-fold predictions
  table, `split = "cv"`).
- **Equal tuning budget:** each model family gets at most **20 configurations**, chosen
  before looking at results. List the grid in the experiment config. A model that needs
  more tuning to win hasn't won.
- **Seeds:** stochastic models (HMM, GRU, …) are run with **3 seeds**; report the mean and
  spread.

## 4. Confirmation on val

- Val is used to compare **finished** candidates, each fixed by CV in §3.
- **Before** running val, write the comparison into the experiment config: which methods,
  and which claim is being tested.
- Every val evaluation is appended automatically to `logs/val_runs.log`, so the number of
  looks is visible.
- Results seen on val must not feed back into design. If they do, that design is
  exploratory, and the claim must be re-confirmed with a fresh CV step plus the next val
  run, and stated as such.

## 5. Claims and statistics

- **Primary endpoint:** AUROC at **t = 10** on the `alive` cohort.
  - Why t = 10: it is early enough to save compute, and the success side still has 121 val
    issues (`docs/PROGRESS.md` Q1).
- **Co-primary:** mean AUROC over all six t (the curve as a whole).
- **A claim "A beats B"** requires the **paired issue-bootstrap 95% CI of the primary
  endpoint to exclude 0.** Everything else is secondary:
  - other values of t;
  - the cohorts (fixed, seen/unseen repo, per acting model);
  - success-positive AUPRC, Brier, the trade-off table.

  Report secondary results, but treat them as supporting evidence, not as claims. Large-t
  results are underpowered (53 success issues at t = 30).
- **Reference baselines** that every new model is compared against:
  - `context_only`: the floor;
  - a symbol n-gram + LR: does the model beat a plain sequence summary?
  - the current best HMM pipeline.

## 6. Test

- Run once, at the end, with `--final` (logged in `logs/test_access.log`).
- Only the comparisons pre-declared in the final report plan, with the §5 endpoints.
- No changes to any model after seeing test.

## 7. Leakage and causality

- Every model must pass the runner's **prefix-invariance check**: changing or deleting
  steps > t must leave the prediction at t unchanged.
- Features must not use `exit_status`, the acting-model name, or repository identity.
  Z-scoring within acting model is allowed (hard rule 4).

## 8. Provenance

Every experiment directory records:
- the config;
- the git commit;
- a hash of `runs.parquet`;
- the split file hash;
- seeds.

A result without these doesn't count.

## 9. Scope statement (for every write-up)

93% of runs come from one agent (SWE-agent + llama-70b) on SWE-bench-style Python
issues. Claims are about this setting. Results per acting model are reported as
secondary.

## 10. Status of results obtained before this protocol

Everything in `dev_docs/03`–`08` was developed on val, so it is **exploratory**. In
particular, the trap-history gain (`dev_docs/08`) is to be re-confirmed under §3–§5
(checklist item 7).
