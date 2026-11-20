# 11 — Readiness for new model families; legacy retired (2026-11-19)

Checklist Phase 1.5 (R0–R7). Goal: SLDS, Kalman/EKF-type models and neural sequence models
can be added as `FailurePredictor`s and compared fairly, with no per-model plumbing. The
evaluation side (splits, folds, protocol, harness, leakage check) was already
model-agnostic. These changes close the gaps on the modelling side.

## 1. What changed

| Item | Change | Where |
|---|---|---|
| R0 | `compare.py` scored CV results with pooled AUROC (the bias fixed in `10`); now within-fold, and it refuses to pair results from different modes | `scripts/compare.py` |
| R1 | **End-to-end runner test** on a synthetic project in a temp dir: CV with a grid and 2 seeds → val reusing the tuned config → saved models reload and reproduce predictions → val log written → test guard → claim guard → rescoring identical | `tests/test_runner_e2e.py` |
| R2 | **Seeds**: `seeds: [0, 1, 2]` in an experiment. Models with `stochastic = True` (HMM-based, neural) are fitted once per seed as `name@s<seed>`; deterministic ones once. Paired comparisons expand per seed; `seed_summary.csv` gives mean/sd/min/max of AUROC and ΔAUROC across seeds | `runner.py`, `models/base.py` |
| R3 | **`group_holdout(runs, frac, seed)`**: split train runs by *issue* for early stopping or internal selection inside `fit` | `models/base.py` |
| R4 | **Tuning**: `grid: {param: [values]}` on a model spec (≤ 20 configs, enforced). In CV, each config is scored by within-fold AUROC at `eval.primary_t` (= 10). The best is kept (ties → first listed) and written to `results/<exp>/cv/tuning.yaml` and `tuning.csv`. val/test **reuse that choice automatically** and refuse to run without it | `runner.py` |
| R5 | **Saved models**: val/test runs save every fitted model to `results/<exp>/<mode>/models/<method>.pkl` (pickle by default; override `save`/`load` e.g. for torch `state_dict`s) | `runner.py`, `models/base.py` |
| R7 | **Shared step encoder** (`encoding.py`) + the design note below | `encoding.py` |
| – | Logs path is configurable (`paths.logs`), so tests never write to the real logs | `runner.py`, `default.yaml` |
| – | The runner saves `auroc_vs_t.png` (AUROC per t with CI bands) | `runner.py` |

R6 (pinned environment, deep-learning/SSM extras) is being handled separately.

**Tuning caveat.** The CV score of the *chosen* configuration is optimistic: it was picked
for being best on those same folds. That's why the protocol confirms on val. Report the
val number for the tuned model, not its CV score.

## 2. Nothing solid was broken: checks

- **Bit-identical on real data.** `behavior` and `hmm_hist+behavior` were re-run in CV
  through the refactored runner (throwaway experiment, since deleted). Compared with
  `results/confirm_trap_features/cv/predictions.parquet`: 218,089 rows each,
  **max |new − old| = 0.0**.
- Existing experiment files behave exactly as before: no `grid` and one seed means the
  same method names and outputs.
- `pyflakes` is clean on `src/`, `scripts/`, `tests/`. **102 tests pass** (was 96).
- The new end-to-end test caught a real bug before it reached a real run: the seed
  summary printed `r.item`, which pandas resolves to the `Series.item` method rather than
  the column.

## 3. Legacy retired

| Removed | Why it's safe |
|---|---|
| `scripts/05_early_prediction.py` | Superseded by `run_experiment.py`. The ported models reproduce its predictions to < 1e-7 (`dev_docs/09`). It's still in git history (e.g. commit `b94b5fb`). |
| `configs/experiments/reproduce_05.yaml` | One-off reproduction check, done and documented in `dev_docs/09` |
| `features.build_prefix_table`, `features.hmm_features`, `features.normalize_within_model` | Only `05` used them. The same logic lives in `FeatureLR` / `WithinModelScaler` |
| `evaluate.evaluate_experiment` | Only `05` used it. The runner calls the harness directly |
| config `early.C`, `early.class_weight`, `early.normalize_within_model`, `eval.paired` | Only `05` read them. Classifier settings live in model specs; pairs in experiment files |

**Kept on purpose:** `03_train_hmm.py` and `04_interpret.py`. They're still the HMM
*interpretation* path (state tables, traps, example runs). But `03` selects K by **val**
likelihood, which the protocol doesn't allow for development decisions. Both will be
replaced when K selection moves to CV (checklist item 8). Until then, use them only for
interpretation, not for model selection claims.

## 4. Design note: continuous-state models on our (categorical) observations

Our observation at each step is a **categorical** symbol (12 values), plus a few binary
flags. The model families on the roadmap make different assumptions about observations:

| Model | Latent state | Observation model it assumes | Fit to our data |
|---|---|---|---|
| HMM (ours) | discrete | categorical | exact |
| Linear dynamical system / Kalman filter | continuous, Gaussian | **Gaussian, linear** | poor if fed one-hot vectors directly |
| Extended / unscented Kalman filter | continuous | nonlinear, Gaussian *noise* | same problem; the nonlinearity doesn't fix discreteness |
| SLDS (switching LDS) | discrete regime + continuous state | Gaussian per regime | as above for the continuous part |
| Recurrent SLDS | as SLDS, regime transitions depend on the state | Gaussian | as above |
| GRU / transformer / Mamba | deterministic vector | none (discriminative) | fine on encoded steps |

The issue: a Kalman filter on one-hot vectors treats "symbol 3" as a point in 12-D space
with Gaussian noise around it. It *runs*, and it can even predict, but its likelihood and
uncertainty are meaningless. The probabilities aren't probabilities of the actual
symbols, so filtering-based features (likelihood, posterior variance) are distorted.

Principled options, roughly in order of effort:

1. **Gaussian observations on an encoding** (simplest; fine for prediction). Use the
   shared step encoder (19-D), optionally smoothed over a short window or projected to a
   few dimensions (e.g. PCA), and treat that as approximately continuous. Be honest
   that the likelihood is approximate; compare models by AUROC, not likelihood.
2. **Categorical (softmax) emissions from a continuous state**, i.e. a
   "multinomial/Poisson LDS". The filtering posterior is no longer Gaussian, so use an
   approximation: EKF/UKF-style linearisation of the softmax, Laplace approximation, or a
   particle filter. This is the principled Kalman-type model for our data, and where
   *extended* Kalman genuinely earns its name here.
3. **SLDS / rSLDS with discrete regimes**: the regimes play the role of HMM states (nameable
   traps), and the continuous state captures within-regime drift (e.g. "how deep into the
   loop"). Use option 1 or 2 for the emissions. Inference: Gibbs sampling or variational
   (as in the `ssm` / `dynamax` libraries), and causal filtering for prediction (hard
   rule 2).
4. **Neural**: GRU on the encoder output, trained discriminatively with the grouped
   holdout for early stopping. No observation model is needed.

Whatever the choice, each continuous-state model must still:
- predict through `predict_proba(prefix_view(runs, t), t)` using **filtering only**;
- pass the runner's leakage check;
- declare `stochastic = True` if its fit depends on the seed.

## 5. Step encoder (`src/hmm_agents/encoding.py`)

19 features per step, each computed from steps ≤ i only:

| features | meaning |
|---|---|
| `sym_*` (12) | one-hot action × ok/err symbol |
| `no_match`, `success_msg`, `test_passed` | parser flags |
| `repeat_cmd` | exact command already issued earlier in the run |
| `new_view`, `new_edit` | first time this file is viewed / edited |
| `log_pos` | log(1 + step index) |

API:
- `encode_run(row, t)` → (T × 19);
- `encode_prefixes(prefix_view)` → list;
- `pad_batch(seqs, max_len)` → (N, T, 19) plus a mask. Long sequences keep their *last*
  `max_len` steps.

`ENCODER_VERSION = 1`. Bump it if the features change, and record it in model configs.

Tests check the hand-worked flags, causality (encoding a t-prefix equals the first t rows
of the full encoding), consistency with `prefix_view`, and padding.

Extensions to consider later, with care for causality (see `docs/PROGRESS.md` Q4): error
*type*, same-error-repeated, distance since a file was last touched.

## 6. How to add a model now

1. Subclass `FailurePredictor` in `src/hmm_agents/models/<name>.py`. Implement `fit`
   and `predict_proba`, and set `stochastic`. Use `encode_prefixes` / `pad_batch` for
   sequence input and `group_holdout` for early stopping.
2. Register it in `models/__init__.py` (`REGISTRY`).
3. Write `configs/experiments/<exp>.yaml` with the model spec (optional `grid`),
   `seeds`, the reference baselines (`ngram+behavior`, `hmm_hist+behavior`) and `paired`
   comparisons.
4. Run `--mode cv`, decide, then write the `claim` and run `--mode val` once.
