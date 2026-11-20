# 07 — Fixes: calibrated classifier, more HMM restarts (2026-11-19)

Two problems surfaced in `05_frozen_baseline.md` and `06_evaluation_harness.md`. Both are
fixed here before any new features are added, so that the trap-feature experiment
starts from a sound baseline.

## Fix 1: calibrated probabilities

**Problem.** Every logistic regression used `class_weight="balanced"`. That reweights
the classes to 50/50, so p_fail is centred near 0.5 while the real fail rate is
84–96%. The harness showed Brier 0.22–0.25 for every method, worse than
`brier_prior` (0.03–0.14), the score of always predicting the base rate. AUROC doesn't
care about this, but a "stop if p_fail > x" rule, or any probability we report,
would be wrong.

**Fix.** New config key `early.class_weight`, default `null` (plain maximum
likelihood). A plain LR fit with log-loss is approximately calibrated on data like
its training data. `"balanced"` remains available for reproducing older results.

**Expected effect.** Brier should drop below `brier_prior`. AUROC should move only
slightly, since the weighting changes the fit a little but not what is ranked high.
The paired comparison `calibrated` vs `baseline` checks that.

## Fix 2: HMM restarts

**Problem.** The K=8 fit in `05` reached val LL −1.194/step against −1.121 in `03`, on
almost the same data.

**Diagnosis** (2026-11-19). Was it a bad local optimum, or did EM stop too early
(`tol`)? To find out, EM was continued from the saved K=8 model for 120 more iterations:

```
start (22 iters): val −1.1935
+20 iters:  train −1.2101  val −1.1932
+60 iters:  train −1.2101  val −1.1931
+120 iters: train −1.2101  val −1.1931
```

It was fully converged. **A genuine local optimum**, so `tol` is fine and the fix is more
random restarts.

**Fix.**
- `hmm.n_init`: 3 → **10**.
- `CategoricalHMM` now records `restart_ll_` and `restart_iters_` (final train
  LL/step and EM iterations of every restart), saved in the `.npz`.
- `03_train_hmm.py` prints every restart's LL and adds columns to `hmm_selection.csv`:
  - `restart_ll_best`, `restart_ll_worst`;
  - `restarts_near_best`: restarts within 0.005 of the best, i.e. how often EM finds
    the top optimum;
  - `n_restarts`.

  If `restarts_near_best` is 1 of 10 at some K, that K's optimum is fragile and its
  states should not be trusted without a seed check.
- Cost: about 1 s per EM iteration at K=8 on 8,000 runs, so 10 restarts are a few
  minutes per K.
- Test: `tests/test_hmm.py::test_restart_lls_recorded_and_saved`.

## Results

Two experiments were run, each changing one thing:
- `calibrated` = Fix 1 only (same HMM as `baseline`);
- `restarts10` = Fix 1 + Fix 2 (new HMM, same classifier as `calibrated`).

### Fix 1: calibration works, ranking untouched

`compare.py baseline:behavior → calibrated:behavior`:
- **AUROC change −0.001 to +0.001** at every t (CIs within ±0.01);
- **Brier −0.10 to −0.19**.

| t | brier_prior | Brier before (balanced) | Brier now | skill = 1 − Brier/prior |
|---|---|---|---|---|
| 3 | .137 | .236 | .134 | 2% |
| 10 | .118 | .226 | .113 | 4% |
| 20 | .054 | .219 | .053 | 2% |
| 30 | .034 | .220 | .034 | 0% |

The probabilities are now honest, but they barely beat the base rate (skill 0–4%). That's
what AUROC ≈ 0.68 against an 86–97% fail rate means: the model ranks runs usefully, but
it can rarely say a run is *much* more or less likely to fail than average. The
stopping trade-off, which only needs a ranking, is unchanged (stop 10% at t=10 → 3.4%
of successes lost, 16% compute saved).

### Fix 2: restarts find much better optima, but EM is fragile

| K | val LL/step | best restart (train) | worst | restarts within 0.005 of best |
|---|---|---|---|---|
| 3 | −1.359 | −1.389 | −1.466 | 3/10 |
| 4 | −1.279 | −1.307 | −1.361 | 3/10 |
| 5 | −1.250 | −1.272 | −1.292 | 4/10 |
| 6 | **−1.159** (was −1.220) | −1.180 | −1.319 | **1/10** |
| **8** | **−1.112** (was −1.194; 03 run: −1.121) | −1.131 | −1.221 | **1/10** |

- K = 8 is selected again, now with the best likelihood of any run so far.
- **At K = 6 and K = 8, only 1 of 10 restarts reaches the best optimum.** The
  runner-up at K=8 is 0.024 nats/step worse. So the good solution is found by luck,
  which explains why `05` (3 restarts) missed it. Larger K (needed, since K=8 is still
  at the grid edge) will need even more restarts, or better initialisation
  (e.g. k-means on symbol windows, or growing K by splitting states).

**States of the new K=8 model** (≥ 3 consecutive Viterbi steps = entered; clf_train + val):

| State | Emits | Dwell | Enter | Success if entered | Entry | exit_context | Name |
|---|---|---|---|---|---|---|---|
| S6 | inspect+ok .85, inspect+err .13 | 7.1 | 74.9% | 15.1% | 0 | 34% | Exploring (50% start) |
| S4 | edit+ok .95 | 1.4 | 24.7% | **20.0%** | 5 | 29% | Edit (start of edit→run cycle) |
| S7 | test+err .58, test+ok .26, submit .13 | 1.0 | n/a | n/a | n/a | n/a | Run/check |
| S3 | edit+err .47, inspect+ok .45 | 2.1 | 13.9% | 11.2% | 10 | 43% | Attempting an edit |
| **S5** | **edit+err .96** | 27 | 11.8% | **4.5%** | 9 | **73%** | **Broken-edit loop** |
| **S2** | **inspect+err .85** | 48 | 3.3% | **4.0%** | 5 | 60% | **Lost searching** |
| **S0** | other+err .35, test+ok .21, other+ok .14 | 29 | 2.9% | **7.2%** | 7 | 57% | **Can't run / tooling** |
| **S1** | test+err .44, inspect+ok .17, idle+ok .10 | 76 | 2.7% | **8.7%** | 9 | 52% | **Stuck re-running / idling** |

This structure is almost the same as the first full run (`03`), with its short
edit↔run cycle. **The broken-edit loop, lost-searching and can't-run traps have now
appeared in all three fits**, with success 4–9% if entered (base 16.8%) and entry at
step 5–9. That is good evidence they're real. The idle state of `05` is absorbed into S1
(stuck re-running); there's no separate fix-and-verify state at this optimum.

### Fix 2 and prediction: no change

`compare.py calibrated:hmm+behavior → restarts10:hmm+behavior`: ΔAUROC between −0.011
and +0.005 on alive, every CI includes 0. **A much better likelihood (+0.08
nats/step) buys no predictive gain.** This is the third piece of evidence (after
`05` §1 and `06`) that the HMM's *current features* (filtered state + LL per step) are
the bottleneck, not the HMM fit.

hmm+behaviour vs behaviour in `restarts10`: +0.016, +0.010, +0.005, +0.007, −0.003,
+0.002 (t=3…30). P(better) is .94/.96 at t=3/5, but every CI still includes 0.
(The unseen-repo hint from `06` disappeared: −0.033/−0.051 at t=20/30 here. It was
noise, as suspected.)

### Takeaways

1. The new reference is **`results/restarts10/val/`** (calibrated LR, 10-restart HMM).
2. Calibrated probabilities are correct but carry little information beyond the base
   rate. **Use rankings (trade-off curve), not raw thresholds.**
3. EM at K ≥ 6 is fragile (1/10 restarts find the optimum). Before extending the K
   grid, improve initialisation or restarts.
4. The traps are stable across fits. The obvious next step is **trap-history
   features**.
