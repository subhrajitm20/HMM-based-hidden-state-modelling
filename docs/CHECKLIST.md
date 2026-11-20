# Checklist

This is the single to-do list for the project. Work top to bottom, one item at a time.
Tick an item only when the code is done, the tests pass, and the result is documented
(`dev_docs/NN_*.md`, plus `docs/PROGRESS.md` if results changed).

The ordering principle: **make the approach correct before making the models better.** The
HMM is the main baseline that every later model will be compared against, so the
comparison itself has to be sound first. Items marked *(audit A1…E12)* come from the
limitations audit of 2026-11-19.

## Done

- [x] Parser revamp: 12 symbols, 145/150 steps correct by hand (`dev_docs/02`)
- [x] All 12 shards (`dev_docs/02`)
- [x] Frozen, issue-grouped splits; test locked behind `--final` (`dev_docs/04`)
- [x] Evaluation harness: issue-bootstrap CIs, paired differences, cohorts, trade-off (`dev_docs/06`)
- [x] Calibrated classifier; 10 HMM restarts (`dev_docs/07`)
- [x] Trap-history HMM features: first HMM gain over behaviour, found on val, to be re-confirmed (`dev_docs/08`)
- [x] Plain-language overview (`docs/PROGRESS.md`)
- [x] Items 2–6: interface, runner, leakage check, port, n-gram baseline, provenance (`dev_docs/09`)

## Phase 1: make the comparison correct

- [x] **1. Evaluation protocol** (`docs/PROTOCOL.md`, signed off 2026-11-19): primary endpoint, training-data
      budget, tuning rules, how val and test are used, multiple comparisons *(A1–A4)*
- [x] **2. `FailurePredictor` interface plus a runner** that enforces the protocol: same
      training data for every model, cross-validation mode, writes the predictions
      table *(B5)*
- [x] **3. Model-agnostic leakage check** in the runner: perturbing steps > t must not
      change the prediction at t *(B6)*
- [x] **4. Port existing methods** into the interface (context, behaviour, hmm, hmm_hist,
      and the +behaviour variants). They must reproduce `results/trap_features/val/`.
- [x] **5. Sequence baselines**: symbol counts and bigrams + LR (feature group `ngram`).
      Whether the HMM beats it is tested in item 7 *(C7)*
- [x] **6. Provenance and scope**: git commit and data hash in every experiment config;
      per-acting-model cohort in the harness *(E10, E11)*
- [x] **7. Re-confirm the trap-history result under the protocol** (`dev_docs/10`).
      Primary confirmed (CV +0.014, val +0.021 at t=10); secondary not supported: the HMM
      features are equivalent to `ngram+behavior`
- [x] **7b. Diagnostics (CV): HMM vs n-gram** (`dev_docs/12`). The n-gram edge was the
      data budget; at equal data the HMM ties at t ≤ 20 and wins at t = 5, 30; the HMM
      subsumes n-grams; trigrams don't help
- [ ] **7c. Give the HMM model the full data budget.** First `hmm.fit_on: all` (HMM and LR
      on all train runs; the HMM is unsupervised, so no label leakage) vs the current
      50/50 split, in CV. Cross-fitting (needs state alignment by emissions) only if
      that shows optimism
- [x] Harness fix: within-fold AUROC and trade-off for CV predictions (`dev_docs/10`)

## Phase 1.5: readiness for new model families (SLDS, Kalman/EKF, deep learning)

Audit of 2026-11-19. The evaluation side is model-agnostic; these gaps are on the modelling
side. Done items are documented in `dev_docs/11`; legacy `05` and its helpers are retired.

- [x] **R0.** `compare.py` used pooled AUROC for CV results; now within-fold, and refuses to
      pair different modes
- [x] **R1. End-to-end runner test** on a tiny synthetic `runs.parquet` (the runner is
      currently checked only by manual smoke runs)
- [x] **R2. Multiple seeds** in the runner (protocol §3: 3 seeds for stochastic models),
      with aggregated reporting
- [x] **R3. Grouped internal validation helper** for early stopping (split train by
      *issue*, never by run)
- [x] **R4. Tuning helper**: a grid of ≤ 20 configs per model family, scored by CV on the
      primary endpoint, grid recorded in the result; val confirms the chosen config
- [x] **R5. Save fitted models** (val/test mode) next to the results, for explanation work
      without refitting
- [ ] **R6. Environment** (owner: user): pin versions (lock file); optional extras for deep learning
      (torch; check Python 3.14 support) and state-space models (e.g. JAX/dynamax or our
      own implementation)
- [x] **R7. Shared step encoder + design note** (`encoding.py`, `dev_docs/11` §4–5): per-step numeric representation for
      continuous-state models; how SLDS and Kalman/EKF handle *categorical* observations
      (Gaussian on embeddings vs categorical emissions with approximate filtering).
      Done when the first continuous model starts.

## Phase 2: make the HMM baseline sound

- [ ] **8. Choose K properly**: better initialisation (k-means on symbol windows or state
      splitting); grid 8–20; pick by CV AUROC on train plus state stability across seeds,
      not val likelihood *(C8; `docs/PROGRESS.md` Q2)*
- [ ] **9. Imbalance check for the HMM**: does a success-balanced `hmm_train` sample give
      more or different success-side states? (`docs/PROGRESS.md` Q1)
- [ ] **10. Speed**: vectorise `behavior_features` (currently `iterrows`) *(E12)*

## Phase 3: make explanations measurable

- [ ] **11. Explanation contract**: `explain(run, t)` output format, shared by all models *(D9)*
- [ ] **12. Explanation metrics without labels**: stability across seeds and refits;
      faithfulness (removing the named factors changes the prediction) *(D9)*
- [ ] **13. Cleaner HMM explanations**: one feature per state (e.g. occupancy only) or
      L1, so coefficients are readable; ablation of history groups
- [ ] **14. Human labels**: hand-label failure reasons for about 50 failed val runs;
      measure agreement with the traps *(D9)*

## Phase 4: other models (each one is a `FailurePredictor`)

- [ ] **15.** LightGBM on the same features, plus SHAP
- [ ] **16.** HMM with shared emissions and class-specific transitions (interpretable
      success-vs-failure contrast; *not* two separate HMMs, see `docs/PROGRESS.md`)
- [ ] **17.** Discrete-time hazard model
- [ ] **18.** HSMM / sticky HDP-HMM (explicit dwell times, K learned from the data)
- [ ] **19.** GRU (black-box accuracy ceiling); neural HMM (hybrid)

## Final

- [ ] **20.** One run on `test` with the protocol's pre-declared comparisons; write the report
