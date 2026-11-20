# 09 — Model interface, protocol runner, n-gram baseline (2026-11-19)

Checklist items 2–6, implementing `docs/PROTOCOL.md` (signed off 2026-11-19). From now on
**every model is a `FailurePredictor`, and every result comes from
`scripts/run_experiment.py`.** `05_early_prediction.py` is kept only as the
pre-protocol legacy script (see `reproduce_05` below).

## 1. The contract (`src/hmm_agents/models/base.py`)

```python
class FailurePredictor:
    name: str
    def fit(self, runs, y_fail, prefixes): ...    # full TRAIN runs (no target column) + labels
    def predict_proba(self, prefix_runs, t): ...  # -> P(fail) per row
    def explain(self, prefix_runs, t): ...        # optional, checklist item 11
    def get_config(self): ...                     # recorded in the experiment's config.yaml
```

**Causality is enforced structurally.** At prediction time a model only ever receives
`prefix_view(runs, t)`:
- every per-step column (`symbols`, `actions`, `errors`, `commands`, …) is cut to the
  first t steps;
- of the per-run columns, only a **whitelist** is kept: `run_id`, `instance_id`,
  `model_name` (for within-model z-scoring only) and `issue_len`.

So `target`, `exit_status`, `n_steps`, `split`, and any column added to
`runs.parquet` later, are invisible. A model can't see the future even by accident.

Registry (`models/__init__.py`): experiment files name a model `type`, and
`build_model(spec)` constructs it. Adding a new model means writing one class and adding
one registry line.

## 2. `FeatureLR`: the existing baselines, ported

`models/feature_lr.py`: one logistic regression per t, trained on the train runs alive at
t, on any combination of feature groups:

| group | features |
|---|---|
| `context` | log issue length |
| `behavior` | 15 hand-built prefix features |
| `hmm` | filtered P(z_t = k) + log-lik per step |
| `hmm_hist` | trap history (`dev_docs/08`) |
| `ngram` | **new**: unigram (12) + bigram (144) symbol frequencies of the prefix |

- **HMM handling:** if any HMM group is used, `fit` fits the HMM on the train runs whose
  frozen split is `hmm_train`, and the LR on those that are `clf_train`. The fitted HMM
  is **cached** in `models/cache/hmm_<hash>.npz`. The hash covers the exact training
  issues and settings, so CV folds and sibling models (`hmm+…`, `hmm_hist+…`) share one
  fit. `hmm: {path: …}` loads a given HMM instead.
- **Data budget (protocol §2):** models without an HMM now train their LR on **all**
  train runs (`fit_on: all`, the default), about 2× what the old `05` gave them. The HMM
  models still use half for the HMM and half for the LR. That handicaps them, and that is
  their design choice, allowed by the protocol. Cross-fitting the HMM would remove it.
- Behaviour features are cached by `(run_id, t)`, so CV doesn't recompute them per fold.

**Reproduction check (item 4).** `configs/experiments/reproduce_05.yaml` sets up the
six old feature sets with the old settings (`fit_on: clf_train`, the HMM from
`models/hmm_best.npz`). Their val predictions were compared with
`results/trap_features/val/predictions.parquet` directly (not through the runner, so no
new val look was logged):

```
context_only       max |p_new - p_old| = 0.00e+00
behavior           max |p_new - p_old| = 0.00e+00
hmm                max |p_new - p_old| = 0.00e+00
hmm+behavior       max |p_new - p_old| = 3.33e-16
hmm_hist           max |p_new - p_old| = 1.72e-12
hmm_hist+behavior  max |p_new - p_old| = 7.63e-08
```

That's identical up to floating-point summation order, so the port is faithful.

## 3. The runner (`src/hmm_agents/runner.py`, `scripts/run_experiment.py`)

```bash
python scripts/run_experiment.py configs/experiments/<name>.yaml --mode cv     # development
python scripts/run_experiment.py configs/experiments/<name>.yaml --mode val    # confirm, logged
python scripts/run_experiment.py configs/experiments/<name>.yaml --mode test --final
```

An experiment file lists `name`, `claim` (required for val/test), `models` (specs) and
`paired` (comparisons).

| mode | train | scored | notes |
|---|---|---|---|
| `cv` | 4 of 5 frozen folds of train | the held-out fold (all 5 → out-of-fold predictions for every train run) | development (§3); seen/unseen-repo cohorts are skipped (every issue is a train issue) |
| `val` | all train | val | needs `claim`; appended to `logs/val_runs.log` |
| `test` | all train | test | needs `--final`; appended to `logs/test_access.log` |

- **Frozen folds:** `configs/folds.csv` (built by `scripts/00b_make_folds.py`, committed).
  5 folds over the 2,513 train issues, stratified by solve rate: 502–503 issues and
  10.6k–11.5k runs per fold, mean solve rate 0.095–0.100.
- **Leakage check (item 3)**, run for every model, every t, on 200 held-out runs:
  1. **future invariance:** reverse everything after step t, add a step, flip the label;
     the prediction must not change;
  2. **order invariance:** shuffle the batch; predictions must follow their runs;
  3. **composition invariance:** predict half the batch alone; same values.

  Checks 2 and 3 catch e.g. batch normalisation left in training mode, a typical GRU bug.
  The test suite includes a deliberately cheating model that standardises within the
  batch, and the check catches it.
- **Provenance (item 6):** `config.yaml` records the git commit plus dirty flag, the
  SHA-256 of `runs.parquet`, `splits.csv` and `folds.csv`, the seed, every model's full
  config, and `leakage_check: passed`.
- **Per-acting-model cohort (item 6):** predictions now carry `model_name`, and the harness
  adds `agent=<name>` cohorts (scope statement, protocol §9).
- Output: `results/<name>/<mode>/{config.yaml, predictions.parquet, metrics.csv,
  tradeoff.csv, paired.csv, coefficients.csv (val/test)}`.

**CV is much more powerful than val.** A smoke run (context and n-gram only, t=5/10,
since deleted) scored 55k out-of-fold runs. AUROC CIs at t=10 were **±0.012**, against
±0.035 on val (12k runs). Development decisions are now both cleaner *and* better powered.

The same smoke run also showed:
- **the n-gram baseline is strong:** `ngram+context` reached CV AUROC .667 at t=10, close
  to what behaviour features give;
- **context only is near chance per agent** (llama-405b: .42, n=697 runs), which is a
  reminder that the small agents' cohorts are tiny.

## 4. Tests

`tests/test_runner.py` (7 tests):
- `prefix_view` hides outcome, length, split and unknown columns;
- `FeatureLR` fit/predict, with and without an HMM (including the cache);
- the cheating model is caught;
- the folds are grouped, balanced, deterministic and cover train only;
- n-gram features are correct on a hand example.

`tests/test_evaluate.py` gains one test for the agent cohorts. Total: 93 tests.

## 5. Next

Item 7: `configs/experiments/confirm_trap_features.yaml`, which pre-declares the claim:
- primary: `hmm_hist+behavior` beats `behavior` at t=10;
- secondary: it also beats `ngram+behavior`.

Run `--mode cv` first, then `--mode val` once, unchanged.
