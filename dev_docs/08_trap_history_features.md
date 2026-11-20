# 08 — Trap-history HMM features (2026-11-19)

## Why

Three findings point to the same gap:
- **The HMM features add nothing to behaviour** (paired CIs include 0 at every t;
  `06`, `07`).
- **A much better HMM fit (+0.08 nats/step) gave no AUROC gain** (`07`). So the bottleneck
  is what we take *out* of the HMM, not the fit.
- **On the fixed cohort of long runs, HMM-alone gets *worse* from t=3 to t=15**
  (.66 → .59, `06`).

The old HMM features were `p_state_k` = P(z_t = k | x_1..t), i.e. only *where the run is
now*, plus mean log-likelihood. A run that spent 8 steps in the broken-edit loop and has
just stepped out looks like a healthy run. But the trap analysis says *having entered* a
trap is what predicts failure (success 4–9% if entered vs 16.8% base, entry at step 5–9).

## What: history of the filtered posteriors

For each prefix, `features.history_from_filtered` summarises the whole sequence of
filtered posteriors P(z_s = k | x_1..s), s = 1..t. Each one uses only steps ≤ s, so
every feature is causal (hard rule 2):

| feature | definition | question it answers |
|---|---|---|
| `occ_state_k` | mean over s ≤ t of P(z_s = k \| x_1..s) | what share of the run so far was spent in state k? |
| `max_state_k` | max over s ≤ t of the same | was state k ever likely? |
| `entered_state_k` | 1 if k was the most likely state for ≥ 3 consecutive steps | did the run *enter* k? (the trap rule from `05`/`07`, made causal: filtered argmax instead of Viterbi) |
| `cur_dwell` | consecutive steps the current most-likely state has held | how long it's been stuck in the current mode |
| `switch_rate` | changes of most-likely state / t | how erratic the run is |

For K=8 that's 3·8 + 2 = 26 features.

They are computed for **every** state, not just hand-picked traps:
- State ids change between fits, so hard-coding "S5 = broken-edit loop" would break.
- Choosing traps by looking at outcomes would be a (mild) form of label use outside the
  classifier.

The logistic regression learns which states matter. For explanation, the learned
coefficients are now saved to `coefficients.csv` (per method, t, feature, on per-model
z-scored features).

Example (val, t=10, 3,000 runs): `entered_state_6` (exploring) = 0.76 on average,
`entered_state_5` (broken-edit loop) = 0.053, `cur_dwell` 1–10 (mean 3.2). One state
(S7, run/check, dwell 1) is never entered by construction. It is constant, so z-scoring
treats it as 0.

## New feature sets in 05

| name | features |
|---|---|
| `hmm_hist` | `hmm` + history (26) + context |
| `hmm_hist+behavior` | `hmm+behavior` + history |

New paired comparisons in `eval.paired`:
- `hmm+behavior → hmm_hist+behavior`: does the history add over the old HMM features?
- `behavior → hmm_hist+behavior`: does the HMM, with history, finally add over behaviour?

The four old feature sets are unchanged. Their numbers must equal `restarts10` exactly,
since the HMM, classifier and splits are all the same, which makes a free sanity check.

Tests (`tests/test_hmm.py::test_history_features_are_causal_and_correct`):
- the features at t computed from the full sequence equal those computed from the
  t-prefix alone (causality);
- a hand-worked argmax path checks entered, dwell and switch rate.

## Results (`results/trap_features/val/`)

Sanity check passed: the four old methods reproduce `restarts10` exactly.

### AUROC, cohort `alive` (95% CI)

| t | behaviour | hmm+behaviour | **hmm_hist** | **hmm_hist+behaviour** |
|---|---|---|---|---|
| 3 | .593 | .609 | .606 | .607 [.566, .645] |
| 5 | .617 | .627 | .624 | .636 [.595, .672] |
| 10 | .680 | .685 | .695 | **.703** [.664, .737] |
| 15 | .679 | .686 | .692 | **.701** [.670, .732] |
| 20 | .708 | .705 | .713 | **.723** [.678, .757] |
| 30 | .714 | .716 | .750 | **.757** [.704, .798] |

### Paired differences

| t | hist+beh − hmm+beh | P | **hist+beh − behaviour** | P |
|---|---|---|---|---|
| 3 | −.002 [−.008, +.004] | .31 | +.015 [−.006, +.035] | .91 |
| 5 | +.009 [+.000, +.018] | .98 | **+.018 [+.003, +.034]** | .99 |
| 10 | **+.017 [+.007, +.029]** | 1.00 | **+.023 [+.005, +.040]** | .99 |
| 15 | **+.015 [+.004, +.027]** | .99 | **+.022 [+.007, +.039]** | 1.00 |
| 20 | +.018 [−.000, +.035] | .97 | +.015 [−.005, +.033] | .92 |
| 30 | **+.041 [+.006, +.073]** | .99 | **+.043 [+.003, +.076]** | .98 |

**The HMM now adds predictive value over behaviour.** The CI excludes 0 at t = 5, 10, 15
and 30, and the point estimate is positive at every t. The effect is modest (+0.02 at
t=10, +0.04 at t=30) but consistent. Also, **`hmm_hist` alone (no hand-built features)
is now at least as good as behaviour** at every t ≥ 3 (.695 vs .680 at t=10, .750 vs
.714 at t=30).

The fixed-cohort decline is gone. `hmm` was .64 → .59 from t=5 to t=15; `hmm_hist` goes
.656 → .681 → .674 → .732 → .750 (t = 5…30). That confirms the diagnosis: the old
features forgot history.

Other metrics move the same way. Success-positive AUPRC at t=10: .275 vs .230 (behaviour).
Brier is slightly lower (.110 vs .113).

**Stopping trade-off at t=10, stop riskiest 10%:**

| method | precision (fail) | successes lost | compute saved |
|---|---|---|---|
| behaviour | 95.3% | 3.4% | 16.3% |
| **hmm_hist+behaviour** | **96.8%** | **2.3%** | **18.1%** |

That's about a third fewer successful runs killed, while saving more compute. At 5%
stopped: 0.7% of successes lost, 11.4% compute saved.

### Caveats

- **The design was motivated by val** (the fixed-cohort drop in `06`). Only one
  feature design was tried, and nothing was tuned on these numbers, so overfitting to
  val is small. But the honest confirmation is the final test run.
- There are 6 t × 2 comparisons. Results at 4–5 of 6 t pointing the same way are
  unlikely to be chance, but any single t could be.

### What the classifier uses (`coefficients.csv`; positive = more likely to fail)

State names from `07` (this fit): S6 exploring, S4 edit, S7 run/check, S3 attempting
edit, S5 broken-edit loop, S2 lost searching, S0 can't run, S1 stuck re-running.

Largest coefficients, `hmm_hist`:
- t=10: `max_state_6` (exploring) −0.45, `switch_rate` −0.27, `occ_state_4` (edit)
  +0.23, `max_state_2` (lost) +0.17, `max_state_5` (broken edit) +0.15.
- t=30: `max_state_6` −0.94 / `occ_state_6` +0.84, `max_state_4` −0.71 /
  `occ_state_4` +0.70, `occ_state_5` (broken edit) **+0.66**, `p_state_2` (lost now)
  **+0.50**, `max_state_5` +0.40, `cur_dwell` +0.36.

How to read them:
- **Trap occupancy predicts failure**: time spent in the broken-edit loop and being lost,
  plus long dwell (stuck in one mode).
- **Exploring and editing appear in opposite-signed pairs** (`max` −, `occ` +). That means
  "having explored or edited at some point" is good, while *spending a large share of
  the run* exploring or in single edits is bad. This is the same story as the
  transition differences (failing runs keep exploring instead of moving on).
- **Caution:** `occ_k`, `max_k`, `entered_k` and `p_state_k` of the same state are
  strongly correlated, so single coefficients are unstable. E.g. `entered_state_5`
  (broken edit) gets a small *negative* weight, because `occ_state_5` already carries
  the signal. **Use these as a guide, not as the explanation.** A cleaner explanatory model
  would keep one feature per state (e.g. only `occ_k`, or L1 regularisation).

### Takeaways

1. **First positive result for the HMM in prediction**: trap-history features beat
   behaviour alone by +0.02 to +0.04 AUROC (paired CI > 0 at 4 of 6 t). The HMM is now
   useful for both prediction and explanation.
2. New best method and reference: **`hmm_hist+behavior` in `results/trap_features/val/`**.
3. Next:
   - a sparse or one-feature-per-state variant for clean explanations, and an ablation
     (which history group carries the gain);
   - stronger classifiers on the same features (LightGBM), since the LR may be leaving
     interactions on the table;
   - improve HMM initialisation, then extend K.
