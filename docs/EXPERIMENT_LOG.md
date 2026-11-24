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
| 10 | 2026-11-20 | Kazedaa | `zoo_classifiers` (cv) | Trees, landmark model, class-conditional Markov chains | **Results not recorded yet** | `14` §5 |
| 11 | 2026-11-20 | Kazedaa | `zoo_hmm_family` (cv) | Class-conditional HMM, rich-alphabet HMM, HSMM, Kalman filter (LDS) | **Results not recorded yet** | `14` §5 |
| 12 | 2026-11-22 | Kazedaa | `exp02_model_explanations.py` (train only) | What the class-conditional HMM and the HSMM say: transition contrast, dwell times | **Output not committed** | `14` |
| 13 | 2026-11-23 | Subhrajit (+ Claude) | smoke check, CV fold 0 only (not a protocol run) | Do the neural models train on real data, and in what time? | GRU 30 s/fit, MLP 8 s/fit. Fold 0, t = 10: GRU .708, ngram+beh .686, MLP .663. t = 30: GRU .827 vs .763. Leakage check passed on real data. One fold, no CI: wait for #14 | `15` §4 |
| 14 | 2026-11-23 | Subhrajit (+ Claude) | `zoo_neural` (cv, 3 seeds) | Neural net alone vs neural net + HMM + Kalman filter; MLP vs GRU; GRU vs references | **GRU is the best model so far:** .701 at t = 10 (.776 at t = 30). It beats ngram+beh by +0.017 to +0.019 and hmm_hist+beh_all by +0.014 to +0.018; the paired CI excludes 0 for all 3 seeds. Within issue the gain is ~+0.01 (n.s.) at t = 10 and +0.03 to +0.05 (sig.) at t = 20. **Adding HMM + Kalman inputs doesn't help** (−0.001 to −0.005 at t = 10; the HMM input hurts slightly, the Kalman input is neutral). GRU ≫ MLP (order matters). Kalman adds nothing to the HMM in the LR. CV only: val confirmation pending | `15` §5 |
| 15 | 2026-11-23 | Subhrajit (+ Claude) | early look at #14: all models on CV fold 0, seed 0 (not a protocol run) | Same questions, before the full run finishes | At t = 10 / t = 30: GRU .708 / .827 pooled and .590 / .761 within issue. hmm_hist+beh_all: .690 / .770 pooled, .568 / .706 wi. ngram+beh: .686 / .763 pooled, .571 / .630 wi. **Adding HMM + Kalman inputs to the GRU doesn't help** (.699 / .807; .591 / .718 wi). MLP .663 / .683. Kalman adds nothing to the HMM in the LR. One fold, one seed, no CI: wait for #14 | `15` §4 |
| 16 | 2026-11-23 | Subhrajit (+ Claude) | `zoo_cnn` (cv, 3 seeds) | Causal 1-D CNN as a control for the GRU: recurrence vs learned patterns (cnn vs gru); does history older than 7 steps matter (cnn_w7 vs cnn); CNN vs references | **Recurrence wins.** cnn (31-step window = whole prefix, 2.3× the GRU's parameters) .689 at t = 10, vs gru .701. Its gap to the GRU grows to −0.035 to −0.050 at t = 30, and −0.033 to −0.044 within issue at t = 20 (all seeds significant from t = 20). **Older history matters:** cnn_w7 (7-step window) falls to .647 at t = 30; cnn − cnn_w7 = +0.08 to +0.10 (significant). The CNN only ties the n-gram and HMM references | `15` §7 |
