# 14 — Model comparison, part 1: non-deep-learning models (2026-11-20)

Checklist Phase 4, items 15, 15b, 16, 17, 17b, 18, 18b. Course-project plan: compare many
models under one protocol and showcase the findings.

Also closes **7c** (full data budget for the HMM model); see §1.

## 1. 7c result: give the HMM model all the training data

`results/hmm_full_data/cv`, 3 seeds. `hmm_data: all` = HMM and LR both on all train runs;
`split` = HMM on hmm_train, LR on clf_train (the old default).

| t | all − split (mean over seeds) | all − ngram+beh | all − behavior |
|---|---|---|---|
| 3 | +.003 | −.000 | +.007 |
| 5 | +.002 | +.004 | +.010 |
| 10 | **+.005** (CI > 0 in 2/3 seeds) | +.002 | **+.020** |
| 15 | +.007 | −.003 | +.027 |
| 20 | **+.015** | −.006 | +.033 |
| 30 | +.010 (CI > 0 in 1/3 seeds) | −.002 | **+.068** |

- The full budget helps a little and never hurts. The in-sample HMM features (the HMM
  was fitted on the LR's own training runs) cause no visible harm, so **cross-fitting is
  not needed for unsupervised features.**
- At equal data, the HMM ties the n-gram baseline at every t.
- Seeds barely matter: the across-seed spread of every Δ is ≤ 0.007 at t ≤ 15.
- **`hmm_data: all` is the HMM reference from now on** (`hmm_hist+behavior_all`).

## 2. What was added

All new models are options or feature groups of `FeatureLR`, so features, scaling and
prediction code are shared, and differences come only from the part that changes.

| Item | Model | How | Where |
|---|---|---|---|
| 15 | **Gradient-boosted trees** | `classifier: hgb`: sklearn `HistGradientBoostingClassifier` (200 trees, lr 0.05, 31 leaves, min leaf 50, L2 1.0; no subsampling or early stopping, so deterministic) | `feature_lr.py` |
| 17 | **Landmark model** (discrete-time survival-style) | `landmark: true`: ONE classifier over the stacked (run, t) rows of all prefixes, with log t as an input (LR: also every feature × log t, so effects vary smoothly with t). Replaces 6 per-t models | `feature_lr.py` |
| 15b | **Class-conditional Markov chains** | group `markov`: per-t transition tables for failing and successful prefixes (order 1 or 2, START-padded contexts, Dirichlet α = 1); feature = log-likelihood ratio | `models/generative.py` |
| 16 | **Class-conditional HMM** | group `cchmm`: one set of states with **shared emissions**, class-specific start and transition probabilities; EM initialised from the unsupervised HMM of the same runs (so states = the familiar traps); features = LLR, LLR per step. `transition_contrast()` = log A_fail / A_success | `models/generative.py` |
| 17b | **Rich-alphabet HMM** | `hmm: {alphabet: rich}`: symbol × repeat_cmd × new_file × passed = 96 symbols (`encoding.rich_symbols`); same trap-history features | `encoding.py`, `feature_lr.py` |
| 18 | **Explicit-duration HMM (HSMM)** | `hmm: {n_phases: 3}`: each state expanded into 3 Coxian phases with tied emissions (`hmm.PhaseHMM`); dwell-time distributions are no longer geometric. EM starts at the cached plain HMM (`params_from_hmm`). Features use the macro-state posterior | `hmm.py` |
| 18b | **Linear dynamical system / Kalman filter** | group `lds` (`lds.GaussianLDS`, own EM): d = 4 latent dimensions on the 19-D step encoding; features = last filtered mean, mean of filtered means, log-lik per step | `lds.py` |

**Supervised features are cross-fitted.** `markov` and `cchmm` use labels. If they were
fitted on the LR's own training runs, the LR would see in-sample log-likelihood ratios
(more extreme than held-out ones) and overweight them. So `FeatureLR` gives the LR
**out-of-fold** scores: `crossfit_folds` = 5 folds by issue inside the training runs, then
the scorer is refitted on all of them for prediction (`_crossfit`). The unsupervised
groups (`hmm`, `hmm_hist`, `lds`) don't need this (§1).

**Speed tricks.**
- The LDS shares the data-independent covariance recursions across all sequences, and
  computes smoothed covariances once per distinct length.
- The HSMM starts at the plain HMM, so it needs one EM run, not 10 random restarts.
- Timing on 8,000 real runs, per EM iteration: plain HMM 0.57 s, rich 0.84 s, HSMM
  (K = 8 × 3 phases) 1.43 s, LDS 1.61 s.

**Caching.** New HMM settings (`alphabet`, `n_phases`, `phase_n_init`) are left out of
the cache key at their defaults, so every existing cached HMM stays valid. Checked: the
base HMMs of the new experiments hit the 7c cache for fold 0, seeds 0–2. LDS fits are
cached as `models/cache/lds_<hash>.pkl`.

## 3. Checks (nothing solid broken)

- `hmm.py` refactor (`_m_step`, optional `init_params`): an HMM fitted with the old and
  new code is identical (max |diff| = 0.0).
- `PhaseHMM` with 1 phase = `CategoricalHMM` (same transitions to 1e-8). With 3 phases,
  structural zeros and tied emissions survive EM, and dwell pmfs sum to 1.
- LDS: EM is monotone; the filter's log-likelihood equals the exact joint-Gaussian
  density (to 1e-6); filtering is causal (`tests/test_lds.py`).
- Markov context counts checked by hand; a separable toy problem gives LLR > 0 for every
  failure.
- Every new variant passes the runner's leakage check (future, order and batch
  invariance) in tests.
- 112 tests pass; pyflakes is clean.

## 4. Experiments

- `configs/experiments/zoo_classifiers.yaml`: behavior, ngram+behavior,
  hmm_hist+behavior_all (references); hgb on ngram+behavior and on everything; landmark
  LR and landmark hgb; markov1, markov2, markov1+behavior.
- `configs/experiments/zoo_hmm_family.yaml`: sequence models alone (ngram, hmm_hist,
  cchmm, lds) and with behaviour (hmm_hist, cchmm, rich, hsmm, lds).

Both run in CV with 3 seeds for stochastic models. Results: §5.

## 5. Results

*(filled in when the runs finish)*
