# 05 — Reference baseline on frozen splits (2026-11-19)

Steps 03–05 were re-run on the frozen splits from `04_frozen_splits.md`, with the config
unchanged. **This is the reference baseline.** The numbers in `03_first_full_run.md`
used the old splits and are superseded.

## 1. Model selection: a worse EM optimum than last time

| K | train LL/step | val LL/step | BIC | EM iters |
|---|---|---|---|---|
| 3 | −1.392 | −1.364 | 582,467 | 11 |
| 4 | −1.307 | −1.279 | 547,454 | 18 |
| 5 | −1.275 | −1.251 | 534,008 | 23 |
| 6 | −1.244 | −1.220 | 521,353 | 30 |
| **8** | −1.211 | **−1.194** | 508,111 | 22 |

K = 8 was picked again, at the top of the grid. But **the K=8 val LL is −1.194 here vs
−1.121 in the 03 run**: 0.07 nats/step worse. Only about 3% of issues changed split, so
this is not a data effect. **EM landed in a worse local optimum.** With `n_init: 3`, the
K=8 fit is not reliably finding the best solution. The 03 run's K=8 fit needed 56 EM
iterations; this one stopped after 22.

Consequences:
- The state structure differs between the two runs (below), so **"the HMM found trap X"
  is only a claim if X reappears across restarts and seeds.** This is the
  state-stability check in CLAUDE.md, and it is now a priority.
- Cheap fix: raise `n_init` (e.g. 10) for the larger K, and report the spread of val LL
  across restarts.
- Note: the worse-LL model is no worse for prediction (HMM-alone AUROC at t=10: 0.666 vs
  0.653). Likelihood and usefulness for prediction are different things.

## 2. States (K = 8)

From `models/hmm_best.npz`. "Enter" means ≥ 3 consecutive Viterbi steps in the state
(clf_train + val). Base success rate is 16.8%.

| State | Emits (main) | Dwell | Enter | Success if entered | Median entry | Ends in exit_context | Name |
|---|---|---|---|---|---|---|---|
| S7 | inspect+ok .86, inspect+err .13 | 6.8 | 73.7% | 15.0% | 1 | 34% | Exploring (49% start here) |
| S2 | edit+ok .56, test+err .38 | 8.3 | 38.2% | 16.5% | 0 | 42% | Edit→run cycle, run failing |
| S0 | edit+ok .48, test+ok .26, submit .14 | 10.5 | 58.5% | **21.3%** | 5 | 16% | Fix-and-verify / finishing |
| S4 | edit+ok .30, inspect+ok .26, test+err .21, edit+err .20 | 15.5 | 17.3% | 11.5% | 7 | 52% | Mixed struggling |
| **S5** | **edit+err .96** | 16.4 | 15.2% | **6.1%** | 8 | **63%** | **Broken-edit loop** (trap) |
| **S6** | **inspect+err .85** | 42.6 | 3.5% | **4.4%** | 5 | **60%** | **Lost searching** (trap) |
| **S1** | other+err .48, inspect+err .16 | 25.8 | 2.2% | **7.7%** | 7 | **57%** | **Can't run / tooling failures** (trap) |
| **S3** | **idle+ok .39**, other+ok .30, test+err .11 | 54.8 | 0.5% | **3.1%** | 11 | **69%** | **Idling** (trap, new) |

Compared with the 03 run:
- **All three traps came back**, with nearly the same success rates and entry steps:
  - broken-edit loop: 6.1% success vs 5.4% before, entry at step 8 vs 9;
  - lost searching: 4.4% vs 3.8%, entry at step 5 vs 6;
  - can't run: 7.7% vs 7.5%, entry at step 7 vs 7.

  This is the first evidence of stability. Two fits from different data and seeds
  found the same three failure modes.
- **New: an idle trap (S3).** The agent emits `sleep`/`exit`/`echo`-style idle commands
  and stops working. It is rare (0.5% of runs) but the worst outcome of any state (3.1%
  success, 69% exhaust context). This is the `idle` action from `02_parser_revamp.md`
  paying off.
- **Lost:** the short edit/run alternation (old S0/S2/S4, dwell ≈ 1). Here edit+run is a
  single slow state (S2), which helps explain the lower likelihood.

Transition differences, P(·|failure) − P(·|success), largest:
- S7→S7 **+0.112** and S7→S0 **−0.107**: failing runs keep exploring instead of moving to
  fix-and-verify. This is the same top effect as in 03.
- S5→S5 +0.090 and S5→S0 −0.079: they stay in the broken-edit loop.
- S2→S2 +0.077 and S2→S7 −0.068: they keep re-running failing code.
- S6→S6 +0.060 and S1→S1 +0.052: lost and can't-run states are sticky in failures.

## 3. Early prediction (val; positive class = failure)

| t | n_eval | fail rate | context | behaviour | hmm | hmm+behaviour | Δ(hmm+beh − beh) |
|---|---|---|---|---|---|---|---|
| 3 | 12,017 | 0.84 | 0.563 | 0.592 | 0.589 | **0.606** | +0.014 |
| 5 | 11,617 | 0.84 | 0.563 | 0.618 | 0.589 | **0.623** | +0.005 |
| 10 | 9,170 | 0.86 | 0.557 | 0.681 | 0.666 | **0.684** | +0.003 |
| 15 | 6,654 | 0.92 | 0.537 | 0.680 | 0.643 | **0.682** | +0.002 |
| 20 | 5,260 | 0.94 | 0.540 | **0.708** | 0.651 | 0.707 | −0.001 |
| 30 | 3,507 | 0.96 | 0.533 | 0.713 | 0.673 | **0.719** | +0.006 |

- Within ±0.02 of the 03 run everywhere. The largest change is behaviour at t=5 (0.636 →
  0.618), about the size of the fold noise we measured in exp01.
- hmm+behaviour ≥ behaviour at 5 of 6 prefixes, but every gap is ≤ 0.014. **We still
  can't tell whether the HMM adds predictive value.** That needs the CIs from the
  evaluation harness, ideally a *paired* bootstrap (same resampled issues for both
  methods), which is far more sensitive to small differences than two separate CIs.
- AUPRC is still failure-positive and still uninformative.

## 4. Takeaways

1. **Explanation:** the three failure traps are reproducible across two independent fits,
   and the idle trap was added. That's the strongest result so far.
2. **Prediction:** behaviour ≈ hmm+behaviour, about 0.68 at t=10 and 0.71 at t=30. The
   baseline to beat is unchanged.
3. **HMM fitting is unstable** at K=8 with 3 restarts. Before claiming specific states in
   the report: raise `n_init`, extend the K grid, and match states across seeds by their
   emissions.

Outputs: `models/hmm_K{3,4,5,6,8}.npz`, `models/hmm_best.npz`, `results/*.csv`,
`results/example_runs.txt`, `results/figures/`.
