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
- [x] **7c. Give the HMM model the full data budget** (`dev_docs/14` §1): `all` ≥ split
      (+0.005 at t=10, +0.015 at t=20), no in-sample harm, ties n-grams; `all` is the new
      HMM reference. Cross-fitting not needed for unsupervised features
- [~] **7d. Representation vs model rule**: declined by the user (2026-11-20); caveat kept
      in `docs/PROGRESS.md` Q5
- [x] **7e. Within-issue AUROC** (`dev_docs/13`). Done: `auroc_wi` + issue-difficulty
      oracle in the harness. At t=10 all models ≈ 0.59 within issue, and the HMM's pooled
      gain over behaviour is issue-level. Saved results re-scored (2026-11-20)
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

- [x] *(K = 8 by CV + stability: Omkar `k_selection`; equal-budget grid stopped for time; HSMM capacity control done, EXPERIMENT_LOG #18–19)* **8. Choose K properly, and tune every model family with the same budget.** The
      Phase 4 zoo (`dev_docs/14`) fixes K = 8 for all HMM-type models and uses default
      settings elsewhere: valid as **controlled ablations**, not as a ranking (the best K
      differs by family; the HSMM at K = 8 × 3 phases has 24 hidden states). Do:
      equal-budget grids per family in CV (HMM / class-HMM K ∈ {6, 8, 12, 16}; rich
      alphabet K up to 24; HSMM K × phases, plus a plain HMM with the same number of
      hidden states as a capacity control; LDS d ∈ {2, 4, 8}; trees ~6 configs; LR C ∈
      {0.1, 1, 10}), chosen on pooled AUROC at t = 10 with within-issue AUROC reported;
      state stability across seeds; better initialisation (k-means on symbol windows or
      state splitting). Then tuned-vs-tuned comparisons, pre-declared, confirmed once on
      val *(C8; `docs/PROGRESS.md` Q2)*
- [x] **8a. Integrate the `parallel_dev` line** (Subhrajit's E0–E7, 2026-11-23,
      `dev_docs/16`): runnable snapshot in `archive/parallel_dev/`, history kept by an
      `-s ours` merge, replication table (REPORT_MATERIAL §11c), parser and split
      differences measured, distinctness check ported (`state_match.py`)
- [x] **8b. Re-check parallel_dev's K = 14 under the protocol** (`dev_docs/16` §4):
      `k14_check.yaml` (CV, 3 seeds, K = 14 vs 8) and `exp04_k14_modes.py` (distinctness,
      seed stability, do the 14 named modes reproduce on main's data). Done: K = 14 = K = 8
      for prediction (K = 8 stays); 6 named modes reproduce in every seed, stuck
      searching doesn't (EXPERIMENT_LOG #30–31)
- [~] *(skipped for the course submission, 2026-11-22)* **9. Imbalance check for the HMM**: does a success-balanced `hmm_train` sample give
      more or different success-side states? (`docs/PROGRESS.md` Q1)
- [~] *(skipped for the course submission, 2026-11-22)* **10. Speed**: vectorise `behavior_features` (currently `iterrows`) *(E12)*

## Phase 3: make explanations measurable

- [~] *(skipped for the course submission, 2026-11-22)* **11. Explanation contract**: `explain(run, t)` output format, shared by all models *(D9)*
- [ ] **12. Explanation metrics without labels** (course scope: stability of the exp02 findings across seeds only): stability across seeds and refits;
      faithfulness (removing the named factors changes the prediction) *(D9)*
- [~] *(skipped for the course submission, 2026-11-22)* **13. Cleaner HMM explanations**: one feature per state (e.g. occupancy only) or
      L1, so coefficients are readable; ablation of history groups
- [~] *(skipped for the course submission, 2026-11-22)* **14. Human labels**: hand-label failure reasons for about 50 failed val runs;
      measure agreement with the traps *(D9)*

## Phase 4: model comparison (the course project's main result)

Plan (2026-11-20): **compare a range of models under one protocol and showcase the
findings.** Each model is a `FailurePredictor`, run through `run_experiment.py` in CV
(3 seeds if stochastic), and reported with pooled **and** within-issue AUROC, paired CIs
against `ngram+behavior` and `hmm_hist+behavior`, the stopping trade-off, and what it
explains. Non-deep-learning models first.

- [x] *(dev_docs/14 §5a)* **15.** Gradient-boosted trees on the same features (sklearn
      `HistGradientBoostingClassifier`; LightGBM/SHAP optional, R6). Is the LR's
      linearity the bottleneck?
- [x] *(dev_docs/14 §5a)* **15b.** Class-conditional Markov chains (log-likelihood ratio of fail vs success
      transition tables): the control for 16, i.e. do hidden states beat plain
      transitions?
- [x] *(REPORT_MATERIAL §9b, §10)* **16.** HMM with shared emissions and class-specific transitions (interpretable
      success-vs-failure contrast; *not* two separate HMMs, see `docs/PROGRESS.md`)
- [x] *(landmark model, dev_docs/14 §5a)* **17.** Discrete-time hazard model (one model across all t, t as input)
- [x] *(REPORT_MATERIAL §9b)* **17b.** HMM with richer emissions (symbol + step flags): removes the HMM's
      information handicap (`docs/PROGRESS.md` Q5)
- [x] *(PhaseHMM; REPORT_MATERIAL §9b, §11a)* **18.** HSMM / sticky HDP-HMM (explicit dwell times, K learned from the data)
- [x] *(REPORT_MATERIAL §9b)* **18b.** Linear dynamical system / Kalman filter on the step encoder (course
      material; expected weaker on categorical data, `dev_docs/11` §4). Optional: SLDS
- [~] **19.** GRU (black-box accuracy ceiling); neural HMM (hybrid). GRU, MLP control and
      GRU + HMM/Kalman inputs implemented (`models/neural.py`, `dev_docs/15`); `zoo_neural`
      CV done: GRU beats both references at t=10 (+0.014 to +0.019, all seeds); HMM/Kalman
      inputs don't help it. Causal 1-D CNN control (`zoo_cnn`): loses to the GRU from t=10
      on (recurrence matters); a 7-step window loses badly (old history matters).
      Final pre-declared comparison done (`final_comparison`, REPORT_MATERIAL §9e):
      narrowly not met on val, met on test. Neural HMM not started
- [~] *(material in docs/REPORT_MATERIAL.md; report being written)* **19b.** Write-up of the comparison: one table (pooled, within-issue, trade-off,
      interpretability) plus figures

## Final

- [x] *(2026-11-23: `final_comparison`, val then test once; primary claim met on test; REPORT_MATERIAL §9e)* **20.** One run on `test` with the protocol's pre-declared comparisons; write the report
