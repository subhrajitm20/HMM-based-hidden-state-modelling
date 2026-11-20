# 06 — Evaluation harness (2026-11-19)

**Problem.** `05_early_prediction.py` printed one AUROC per method and t, with no
uncertainty. The question we most need answered, *does the HMM add anything over
behaviour features?*, comes down to gaps of 0.003–0.014 (`05_frozen_baseline.md`). A
single number can't tell those apart from noise. Also, every new model would have had to
re-implement its own scoring.

**Solution.** A model-agnostic harness, `src/hmm_agents/evaluate.py`. A model only has to
produce a **predictions table**; the harness scores every model identically.

## 1. The contract: the predictions table

| column | meaning |
|---|---|
| `method` | name of the model / feature set |
| `run_id` | stable run id (`shard × 100,000 + row`, `04_frozen_splits.md`) |
| `instance_id` | the issue (used for the bootstrap and the repo cohorts) |
| `t` | prefix length the prediction used |
| `p_fail` | predicted P(fail \| first t steps), in [0, 1] |
| `fail` | true outcome |
| `n_steps` | run length (for cohorts and compute saved) |

`check_predictions` refuses a table that:
- contains a run with `n_steps <= t` (hard rule 3: the prefix would include the final
  step);
- has duplicate rows;
- has `p_fail` outside [0, 1].

Any future model (HSMM, GRU, LightGBM, …) only has to write this table.

## 2. What it reports

Per **(method, cohort, t)**, each with a **95% issue-level bootstrap CI** (1,000
resamples):

| metric | why |
|---|---|
| `auroc` | ranking quality; the main number |
| `auprc_success` | AUPRC with **success** as the positive class, scored by `1 − p_fail`. Chance = success rate (0.16 → 0.03), so unlike the old failure-positive AUPRC it actually moves |
| `brier` | calibration plus sharpness. Compare with `brier_prior` = fail_rate·(1 − fail_rate), the score of always predicting the base rate |
| `auprc_fail` | old metric, point estimate only, kept for continuity |

**Cohorts:**

| cohort | runs | why |
|---|---|---|
| `alive` | all runs with n_steps > t | the deployment cohort, a different population at each t |
| `fixed` | runs with n_steps ≥ 31 | the *same* runs at every t, so the curve over t shows learning from more steps, not a changing population |
| `seen_repo` / `unseen_repo` | alive runs whose repository is / isn't in the training splits | measures repository leakage (`04_frozen_splits.md`) |

**Paired differences** (`paired_diff`): for two methods, the same issue resamples are used
for both, and the CI is on **metric(B) − metric(A)**. It also reports `P(B better)`, the
share of resamples where B wins. Runs of the same issue push both methods' scores up or
down together, so pairing cancels that shared noise. That makes the paired CI much
narrower than two separate CIs, and it's the right test for "does the HMM add value". The
pairs are configured in `eval.paired` (default: behavior → hmm+behavior, and
context_only → behavior).

**Stopping trade-off** (`tradeoff`): stop the riskiest q ∈ {5, 10, 20, 30, 50}% of the runs
still going at t, and report:
- `precision_fail`: share of stopped runs that were failing;
- `failures_caught`;
- `successes_lost`: share of successful runs we kill;
- `compute_saved`: share of the remaining steps (n_steps − t) not spent.

The reference is random stopping, where precision = fail_rate and successes lost ≈ compute
saved ≈ q. This is the table built by hand in `03_first_full_run.md`, now automatic.

## 3. How the bootstrap works (and why at issue level)

The ~22 runs of one issue share difficulty, so they are strongly correlated. Resampling
individual runs would treat 12,000 val runs as 12,000 independent observations, giving CIs
that are far too narrow. Instead, each bootstrap sample draws the 539 val **issues** with
replacement, and every run inherits its issue's count as a weight.

Metrics are computed as **weighted** AUROC/AP/Brier over all B resamples at once: rows are
grouped by distinct score, and per-group weight sums come from one sparse product. That's
about 30 s for 4 methods × 4 cohorts × 6 t × 1,000 resamples, plus about 12 s per paired
comparison.

`tests/test_evaluate.py` (8 tests) checks:
- unit weights reproduce sklearn's `roc_auc_score`, `average_precision_score` and
  `brier_score_loss` exactly, with and without ties;
- integer weights equal sklearn on physically repeated rows;
- CIs bracket the point estimate;
- a method paired with itself gives a difference of exactly 0;
- a hand-worked trade-off example;
- a leaky table (n_steps ≤ t) is rejected.

## 4. Files and usage

```bash
python scripts/05_early_prediction.py                       # = --exp baseline, val
python scripts/05_early_prediction.py --exp my_idea         # a new experiment
python scripts/compare.py results/baseline/val:behavior results/my_idea/val:hmm+behavior
```

`05` now writes to `results/<exp>/<split>/`:

```
config.yaml          the full config used, the HMM's K, the feature sets
predictions.parquet  the contract table above (all methods)
metrics.csv          one row per (method, cohort, t): point + CI for each metric
tradeoff.csv         one row per (method, t, stop_frac)
paired.csv           configured paired comparisons
auroc_vs_t.png       AUROC vs t with CI bands
```

It no longer writes `results/early_prediction_<split>.csv` or
`results/figures/auroc_vs_t_<split>.png`.

`compare.py` pairs any two methods, even from **different experiments** (it joins on the
stable `run_id`; both must have scored the same runs).

## 5. Known issue the harness will expose

The logistic regressions use `class_weight="balanced"`. That's good for ranking, but it
pushes predicted probabilities toward 50/50 while the real fail rate is 84–96%. So
**Brier will look worse than `brier_prior`**, meaning the probabilities are miscalibrated
even though the ranking (AUROC) is fine. That's expected, not a harness bug. The fix
(dropping the class weighting, or recalibrating on clf_train) is left for when calibration
matters. Ranking metrics are unaffected.

## 6. Results: first harness run (`results/baseline/val/`, frozen splits)

Same models as `05_frozen_baseline.md`, so the point estimates are identical. What's new
is the uncertainty around them.

### AUROC, cohort `alive`, 95% issue-bootstrap CI

| t | n runs / issues | fail rate | context | behaviour | hmm | hmm+behaviour |
|---|---|---|---|---|---|---|
| 3 | 12,017 / 539 | .836 | .563 [.505, .618] | .592 [.547, .632] | .589 [.544, .631] | .606 [.562, .645] |
| 5 | 11,617 / 539 | .838 | .563 [.505, .619] | .618 [.577, .658] | .589 [.544, .633] | .623 [.583, .662] |
| 10 | 9,170 / 536 | .863 | .557 [.498, .618] | .681 [.644, .715] | .666 [.632, .697] | .684 [.644, .718] |
| 15 | 6,654 / 530 | .917 | .537 [.463, .607] | .680 [.649, .710] | .643 [.609, .677] | .682 [.654, .712] |
| 20 | 5,260 / 518 | .943 | .540 [.467, .615] | .708 [.671, .741] | .651 [.611, .694] | .707 [.668, .738] |
| 30 | 3,507 / 490 | .965 | .533 [.437, .614] | .713 [.660, .763] | .673 [.629, .719] | .719 [.668, .766] |

**Each method's CI is about ±0.04.** That's wider than any gap we were arguing about, which
is why the paired test is needed.

### Paired differences (alive)

| t | hmm+beh − beh | P(better) | beh − context | P(better) |
|---|---|---|---|---|
| 3 | +0.014 [−0.007, +0.033] | .91 | +0.029 [−0.019, +0.081] | .90 |
| 5 | +0.005 [−0.007, +0.017] | .81 | +0.055 [−0.006, +0.118] | .96 |
| 10 | +0.003 [−0.010, +0.018] | .65 | **+0.124 [+0.058, +0.191]** | 1.00 |
| 15 | +0.002 [−0.013, +0.018] | .63 | **+0.143 [+0.072, +0.217]** | 1.00 |
| 20 | −0.001 [−0.011, +0.009] | .42 | **+0.168 [+0.086, +0.246]** | 1.00 |
| 30 | +0.006 [−0.007, +0.021] | .79 | **+0.180 [+0.077, +0.292]** | 1.00 |

Pairing shrinks the CI on the difference from about ±0.06 to about ±0.015.

1. **The HMM features add nothing we can detect.** Every CI includes 0. The point
   estimate is positive at 5 of 6 t, so if there is an effect it's at most about +0.02
   AUROC. That is now an established result, not a hunch.
2. **Behaviour features beat the issue-length baseline clearly from t = 10 on**
   (+0.12 to +0.18), but **not at t = 3–5**. Very early prediction is barely better than
   knowing the issue length. Most of the predictive signal arrives between steps 5 and 10.

### Other cohorts

- **Repository leakage: none visible.** Unseen-repo runs score the same or *higher* than
  seen-repo runs. Behaviour at t=10: unseen .695 [.638, .743] vs seen .676 [.633, .720];
  at t=30: .785 vs .696. If the model were leaning on "I know this repository", unseen
  would be lower. Caveat: unseen = 140 issues, mostly one-issue repositories (a different
  population), and the CIs overlap. Conclusion: issue grouping is fine. No need for a
  repository-grouped evaluation for now.
- **HMM on unseen repos.** hmm+behaviour − behaviour is +0.023 [−0.011, +0.052] at t=10
  and **+0.033 [+0.004, +0.065] at t=30**. That's a hint the HMM's structure transfers to
  new projects better than raw features do. It is 1 of 18 non-alive comparisons, so it may
  be chance (multiple comparisons). Worth re-checking with better HMM features.
- **Fixed cohort (the same 3,507 long runs, 96.5% failing, at every t).** Behaviour
  improves steadily with more steps (.631 → .713). **HMM-alone gets worse from t=3 to
  t=15** (.661 → .590) and recovers by t=30. The paired difference is slightly negative at
  t=10–15 (−0.019, CI just touching 0). Reading: the HMM's summary, *"which state am I in
  now"* plus average log-likelihood, forgets history. A long run that is currently in an
  ordinary state looks fine, even if it has already spent 10 steps in a trap. This
  directly motivates **trap-history features** (entered trap k?, steps in trap k,
  current dwell).

### Success-positive AUPRC and Brier

- AUPRC (success positive), behaviour at t=10: **.229 [.181, .280]** vs chance .137 (1.7×
  chance). It is informative, unlike the old failure-positive AUPRC.
- **Brier 0.22–0.25 for every method, worse than `brier_prior` (0.03–0.14).** The
  probabilities are badly calibrated, as predicted in §5, because of
  `class_weight="balanced"`. Ranking is unaffected. Fix it before using probabilities as
  stop thresholds.

### Stopping trade-off at t=10 (behaviour)

| stop riskiest | precision (fail) | failures caught | successes lost | compute saved |
|---|---|---|---|---|
| 5% | 97.2% | 5.6% | 1.0% | 10.0% |
| 10% | 95.3% | 11.0% | 3.4% | 16.2% |
| 20% | 94.2% | 21.8% | 8.4% | 27.5% |
| 30% | 93.4% | 32.5% | 14.4% | 39.8% |
| 50% | 92.4% | 53.5% | 27.8% | 60.4% |

Random stopping would give precision 86.3% and successes lost = compute saved = stop
fraction. Compute saved is about 1.6× the stop fraction because risky runs are also
long. Context-only, by contrast, loses 7.4% of successes at 10% stopped.
HMM-alone is about as good as behaviour here (3.1% lost at 10%).

### What this changes

1. "Does the HMM help prediction?" is answered for the **current HMM features**: not
   measurably. That's a result for the report, not a failure. The HMM's value so far is
   explanation (the traps).
2. Next HMM experiment: **trap-history features** (motivated by the fixed-cohort drop),
   evaluated with `compare.py` against `baseline`.
3. Fix calibration (drop class weighting or calibrate on clf_train) before thresholds or
   Brier are reported.
4. Repository-grouped evaluation is not needed for now.
