# Experiment log

One row per experiment run, newest last, with the question it asked and what came out.
This is the **index**. Design and full results live in the `dev_docs/` entry named in each
row. Add a row for every experiment you run, including failed or inconclusive ones.

Two records are also written automatically by the runner (`scripts/run_experiment.py`):
- `logs/experiment_runs.log`: one line per scored run (cv / val / test / rescore) with the
  commit and every method's pooled / within-issue AUROC at t = 10. Added 2026-11-23, so
  earlier runs are not in it.
- `logs/val_runs.log` / `logs/test_access.log`: every look at val / test (`docs/PROTOCOL.md`).

Conventions:
- **Mode**:
  - `val*` = developed on val before the protocol existed (exploratory);
  - `cv` = 5-fold CV inside train (development);
  - `val` = pre-declared, logged confirmation.
- **AUROC** = alive cohort, t = 10 (the primary endpoint), unless stated otherwise. Δ = paired
  difference with its 95% issue-bootstrap CI. "wi" = within-issue AUROC (`dev_docs/13`).
- Results directories (`results/<exp>/<mode>/`) are git-ignored, so the numbers here and in
  `dev_docs/` are the shared record.

## Log

| # | Date | Who | Experiment (mode) | Question | Outcome | Doc |
|---|---|---|---|---|---|---|
| 1 | 2026-11-18 | Kazedaa | `exp01_parser_decisions.py` (train only) | Is an empty search an error? What counts as "a test passed"? | Empty search = error. Passed = suite OR success message. No effect on prediction. | `02` §5 |
| 2 | 2026-11-19 | Kazedaa | `baseline` (val*) | Reference HMM (K = 3–8) + behaviour/context LR on the frozen splits | K = 8. Traps found: broken-edit loop, lost searching, can't run, idle. hmm+beh − beh = +0.003 [−0.010, +0.018]: the HMM adds nothing | `05`, `06` |
| 3 | 2026-11-19 | Kazedaa | `calibrated` (val*) | Drop class balancing in the LR | Brier ≤ prior. AUROC unchanged | `07` |
| 4 | 2026-11-19 | Kazedaa | `restarts10` (val*) | 10 EM restarts instead of 3 | Val LL −1.112 (best yet), but no AUROC gain. Only 1/10 restarts find the K ≥ 6 optimum | `07` |
| 5 | 2026-11-19 | Kazedaa | `trap_features` (val*) | Trap-history HMM features | hmm_hist+beh − beh = +0.023 [+0.005, +0.040]: the first HMM gain | `08` |
| 6 | 2026-11-19 | Kazedaa | `confirm_trap_features` (cv, then val once) | Re-confirm #5 under the protocol; compare with n-grams | Primary confirmed: CV +0.014 [+0.001, +0.027], val +0.021 [+0.006, +0.036]. Ties `ngram+behavior` | `10` |
| 7 | 2026-11-19 | Kazedaa | `diag_hmm_vs_ngram` (cv) | Is the n-gram edge a data-budget effect? Does the HMM add on top of n-grams? Do trigrams help? | Yes, it was data. At equal data the HMM ties n-grams (wins at t = 5, 30). Trigrams don't help | `12` |
| 8 | 2026-11-20 | Kazedaa | `hmm_full_data` (cv, 3 seeds) | Fit the HMM and LR on all train runs | +0.005 at t = 10, never worse. `hmm_hist+behavior_all` becomes the HMM reference | `14` §1 |
| 9 | 2026-11-20 | Kazedaa | rescore of #6–8 with `auroc_wi` (cv) | Is the gain run-level or issue-level? | All models ≈ 0.59 wi at t = 10. The HMM's gain over behaviour is issue-level (wi −0.010 [−0.027, +0.007]) | `13` |
| 10 | 2026-11-20 | Kazedaa | `zoo_classifiers` (cv) | Trees, landmark model, class-conditional Markov chains | Trees: −0.014 at t=10, +0.028 at t=30 vs ngram+beh. Landmark trees fix the early loss: .685 pooled / **.610 wi** at t=10, .775 at t=30; vs references sig. only at t ≥ 20 (pooled). Markov chains < bigram counts (−0.032 at t=30). Linear landmark = per-t | `14` §5a |
| 11 | 2026-11-20 | Kazedaa | `zoo_hmm_family` (cv) | Class-conditional HMM, rich-alphabet HMM, HSMM, Kalman filter (LDS) | None beats HMM-LR. Class-cond. HMM + beh −0.016 / −0.046 at t=10/30 (all seeds worse); rich alphabet −0.026 at t=30 (worse); HSMM −0.001 / +0.009 (n.s.); LDS + beh −0.019 / −0.054 (worse). HMM history alone > n-grams alone at t=30 (+0.023, all seeds) | `REPORT_MATERIAL` §9b |
| 12 | 2026-11-22 | Kazedaa | `exp02_model_explanations.py` (train only) | What the class-conditional HMM and the HSMM say: transition contrast, dwell times | Failing runs stay in traps longer; successful runs escape lost searching to productive reading 6–12× more often (pooled across issues, so likely issue-level: see Omkar's exp03); both traps have a sharply decreasing hazard of leaving (lost searching .62–.70 → .05–.07 after 10 steps) vs a constant ~.02 in the plain HMM. Outputs in `results/experiments/exp02/` (git-ignored) | `14` §6 |
| 13 | 2026-11-23 | Subhrajit (+ Claude) | smoke check, CV fold 0 only (not a protocol run) | Do the neural models train on real data, and in what time? | GRU 30 s/fit, MLP 8 s/fit. Fold 0, t = 10: GRU .708, ngram+beh .686, MLP .663. t = 30: GRU .827 vs .763. Leakage check passed on real data. One fold, no CI: wait for #14 | `15` §4 |
| 14 | 2026-11-23 | Subhrajit (+ Claude) | `zoo_neural` (cv, 3 seeds) | Neural net alone vs neural net + HMM + Kalman filter; MLP vs GRU; GRU vs references | **GRU is the best model so far:** .701 at t = 10 (.776 at t = 30). It beats ngram+beh by +0.017 to +0.019 and hmm_hist+beh_all by +0.014 to +0.018; the paired CI excludes 0 for all 3 seeds. Within issue the gain is ~+0.01 (n.s.) at t = 10 and +0.03 to +0.05 (sig.) at t = 20. **Adding HMM + Kalman inputs doesn't help** (−0.001 to −0.005 at t = 10; the HMM input hurts slightly, the Kalman input is neutral). GRU ≫ MLP (order matters). Kalman adds nothing to the HMM in the LR. CV only: val confirmation pending | `15` §5 |
| 15 | 2026-11-23 | Subhrajit (+ Claude) | early look at #14: all models on CV fold 0, seed 0 (not a protocol run) | Same questions, before the full run finishes | At t = 10 / t = 30: GRU .708 / .827 pooled and .590 / .761 within issue. hmm_hist+beh_all: .690 / .770 pooled, .568 / .706 wi. ngram+beh: .686 / .763 pooled, .571 / .630 wi. **Adding HMM + Kalman inputs to the GRU doesn't help** (.699 / .807; .591 / .718 wi). MLP .663 / .683. Kalman adds nothing to the HMM in the LR. One fold, one seed, no CI: wait for #14 | `15` §4 |
| 16 | 2026-11-22 | Kazedaa | `exp02b_stability.py` (train only; seeds 0–2) | Are the exp02 explanations stable across seeds? | Stable: lost searching + broken-edit loop, failing runs staying longer, the 6–12× escape contrast, decreasing hazards. Not stable: 3 of 8 states, editing dwell shape | `14` §6b |
| 17 | 2026-11-22 | Kazedaa | `tuned_comparison` (cv) | Equal-budget tuning of every family | **Stopped 2026-11-23** for time: Omkar's `k_selection` covers K for the HMM; neural nets answer "best model". Kept only the capacity control (#18) | `14` |
| 18 | 2026-11-23 | Kazedaa | `hsmm_capacity` (cv, seed 0) | Is the HSMM's result about durations or about having 24 hidden states? Plain HMM K = 24 vs HSMM 8 × 3 | **Neither helps prediction.** Seed 0, paired, alive: K=24 − K=8 +0.004 / +0.008 / +0.003 at t=10/20/30 (all n.s.); HSMM − K=8 −0.001 / −0.003 / +0.002 (n.s.); HSMM − K=24 −0.004 / **−0.011 [−0.021, −0.001]** / −0.001. Within issue all n.s. The HSMM's value is interpretive (decreasing hazard of leaving a trap), not predictive. `results/hsmm_capacity/cv/capacity_pairs.csv` | `14` |
| 19 | 2026-11-23 | Kazedaa | `final_comparison` (val once, then test once) | Pre-declared: gru beats ngram+behavior and hmm_hist+behavior_all at t=10 | **Attempt 1 (17:35) crashed** in the val-only code path (`coefficients()` on the landmark-trees model) after fitting 3 of 5 models; no metrics were computed or seen, so `logs/val_runs.log` has two entries for this experiment. Fixed + tested; rerun started. **Val (attempt 2, 17:40): primary claim NOT confirmed under the pre-declared rule, narrowly.** gru − ngram+beh at t=10: +0.017 [−0.0004, +0.035] / +0.018 [−0.001, +0.038] / +0.014 [−0.003, +0.031] (0/3 seeds CI > 0); gru − hmm_hist+beh_all: +0.016 [+0.002, +0.030] / +0.018 [+0.001, +0.034] / +0.013 [−0.001, +0.027] (2/3). Same size as in CV; val (539 issues) gives wider CIs. Secondary: gru − hmm within issue at t=20 +0.061 to +0.083 (all CI > 0); hmm_hist+beh_all − behavior +0.026 at t=10 (all CI > 0), within ≈ 0; hmm vs ngram tie; landmark trees − ngram within issue t=10 +0.035 [+0.008, +0.060]. **Test (once, 18:10, logged): primary claim CONFIRMED.** gru − ngram+beh at t=10: +0.033 [+0.017, +0.049] / +0.028 [+0.012, +0.046] / +0.032 [+0.016, +0.048]; gru − hmm_hist+beh_all: +0.026 [+0.011, +0.041] / +0.025 [+0.007, +0.041] / +0.024 [+0.011, +0.037] (CI > 0 in all 3 seeds for both). Pooled t=10: gru .747, landmark trees .726, hmm .722, ngram .716, behavior .709, oracle .954. Within issue t=10 (only 113 mixed issues): gru .669 vs .640–.661, differences n.s. Secondary: hmm − behavior +0.011 to +0.015 at t=10 (CI includes 0 on test), +0.032 to +0.040 at t=20 and +0.073 to +0.089 at t=30 (CI > 0); hmm vs ngram tie at t=10; trees − ngram +0.010 n.s. at t=10, +0.028 at t=20 (CI > 0) | `REPORT_MATERIAL` §9e |
