# 10 — Re-confirming trap-history features under the protocol: CV + val (2026-11-19)

Checklist item 7, first half. `configs/experiments/confirm_trap_features.yaml`, run
`--mode cv`: 5 frozen folds over the 2,513 train issues, 55k out-of-fold runs, 1,000
issue resamples. Pre-declared claim:
- **primary:** `hmm_hist+behavior` beats `behavior` at t=10;
- **secondary:** it also beats `ngram+behavior`; and `ngram+behavior` vs `behavior`.

Data budget per protocol §2: models without an HMM train their LR on all train runs of
the 4 training folds (~44k). The HMM models fit the HMM on the `hmm_train` part and the LR
on the `clf_train` part, so ~22k each.

## 1. Harness bug found and fixed: pooled out-of-fold AUROC

The first scoring gave `context_only` AUROC **0.446 [0.404, 0.489] at t=30**: below
chance, with a CI excluding 0.5. Per fold, it was 0.458–0.546 (mean 0.507). Cause:

| fold | fail rate | mean p_fail of that fold's model |
|---|---|---|
| 0 | .963 | .956 |
| 1 | .953 | .958 |
| 2 | .953 | .958 |
| 3 | .944 | .961 |
| 4 | **.972** | **.953** |

Each fold's model is trained on the *other* four. A held-out fold with more failures leaves
a training set with fewer, so that model predicts *lower* risk. The fold-level offsets are
therefore anti-correlated with fold fail rates, and pooling the five folds into one AUROC
rewards the wrong ordering. A weak model suffers most. For the real models the bias was
≤ 0.002 at t=10 and ≤ 0.012 at t=30.

**Fix** (`evaluate.py`; this is the harness, not the protocol):
- With a `fold` column (added by the runner in CV mode), AUROC counts **only pairs within
  the same fold**. The num/den of the Mann–Whitney statistic are summed over folds.
- The stopping trade-off takes the riskiest q% **within each fold**.
- AUPRC and Brier stay pooled. Brier is per-row, and AP has no standard within-stratum
  form.
- Saved predictions can be re-scored without refitting:
  `run_experiment.py <exp> --mode cv --rescore`.
- Tests: a synthetic fold-offset example is < 0.45 pooled and 0.5 ± 0.05 within-fold;
  a within-fold trade-off example.

After rescoring, `context_only` is 0.488–0.529 at every t (≈ chance, as it should be).
All numbers below are rescored.

## 2. Results (CV, alive cohort)

| t | behavior | ngram+beh | hmm+beh | **hmm_hist+beh** |
|---|---|---|---|---|
| 3 | .600 | .608 | .603 | .604 |
| 5 | .648 | .653 | .646 | .656 |
| 10 | .665 [.647, .683] | **.683** [.664, .702] | .664 | **.680** [.661, .698] |
| 15 | .668 | **.698** | .666 | .688 |
| 20 | .681 | **.721** | .672 | .699 |
| 30 | .678 | **.747** | .675 | .735 |

CIs are about ±0.018 at t=10, half the width of val's (±0.035).

Paired differences, ΔAUROC [95% CI]:

| t | hmm_hist+beh − beh | hmm_hist+beh − ngram+beh | ngram+beh − beh | hmm_hist+beh − hmm+beh |
|---|---|---|---|---|
| 3 | +.004 [−.006, +.015] | −.004 [−.010, +.003] | +.008 [−.000, +.016] | +.001 [−.003, +.004] |
| 5 | +.008 [+.000, +.018] | +.003 [−.004, +.009] | +.006 [−.001, +.013] | **+.010** [+.004, +.017] |
| **10** | **+.014 [+.001, +.027]** | −.004 [−.010, +.005] | **+.018** [+.005, +.029] | **+.015** [+.007, +.025] |
| 15 | **+.020** [+.004, +.035] | −.010 [−.021, +.001] | **+.031** [+.015, +.045] | **+.022** [+.011, +.033] |
| 20 | +.018 [+.000, +.033] | **−.022** [−.034, −.011] | **+.040** [+.025, +.056] | **+.026** [+.012, +.041] |
| 30 | **+.057** [+.035, +.078] | −.013 [−.029, +.005] | **+.070** [+.049, +.090] | **+.060** [+.039, +.082] |

At t=10:
- success-positive AUPRC: behaviour .209, hmm_hist+beh .240, ngram+beh .245;
- stopping the riskiest 10%: successes lost 3.6% (behaviour), 3.7% (hmm_hist+beh),
  3.2% (ngram+beh); compute saved 15.6% / 17.4% / 17.1%.

## 3. What it means

1. **Primary claim confirmed in CV.** Trap-history HMM features beat behaviour features at
   t=10 (+0.014, CI excludes 0), and at every t ≥ 5. Notably, behaviour now trains on
   **twice** the data the HMM model's LR gets. The val finding (`dev_docs/08`) wasn't an
   artefact of looking at val.
2. **The history, not the HMM fit, is what matters.** `hmm_hist+beh` beats `hmm+beh` at
   every t ≥ 5 (+0.010 to +0.060). This is consistent with `dev_docs/07/08`.
3. **But the HMM does not beat a plain n-gram summary.** `ngram+behavior` (symbol and
   symbol-pair frequencies) is as good at t ≤ 10, and *better* at t=20 (−0.022, CI
   excludes 0). **For prediction, everything the HMM features capture so far is also
   captured by counting bigrams.** This is the most important result since the
   harness: without the n-gram baseline we'd have credited the HMM's latent structure
   with a gain that simple sequence statistics already give.
4. **Caveat on 3, the data budget.** The n-gram LR trained on about 44k runs; the HMM
   model's LR on about 22k (the other half went to the HMM). Part of the n-gram advantage
   may be data, not features. Before concluding "the HMM adds nothing over n-grams", run
   the diagnostics below.
5. **The HMM's distinctive value stays in explanation.** n-gram coefficients over 156
   symbol pairs don't name failure modes; the HMM's traps do. A fair summary so far: the
   HMM matches the best simple sequence baseline in prediction, while giving
   interpretable states.

## 4. Next

- **Val confirmation (item 7, second half):** run `--mode val` once with the experiment
  file unchanged. The claim was fixed before CV, so it's still a clean test.
- **Diagnostics in CV (new item 7b; development, allowed):**
  - `ngram+behavior` with `fit_on: clf_train` (same LR data as the HMM model): is the
    n-gram advantage a data effect?
  - `hmm_hist+ngram+behavior`: does the HMM add anything *on top of* n-grams? This is the
    real question for "latent structure helps".
  - cross-fitted HMM (the LR uses all train runs): removes the HMM model's handicap.

## 5. Val confirmation (`results/confirm_trap_features/val/`, logged in `logs/val_runs.log`)

This was run once, with the experiment file unchanged. All models were fit on all 55,259
train runs and scored on 12,094 val runs, and all passed the leakage check.

| t=10 | ΔAUROC [95% CI] | P(b better) |
|---|---|---|
| **hmm_hist+beh − beh (primary)** | **+0.021 [+0.006, +0.036]** | 1.00 |
| hmm_hist+beh − ngram+beh (secondary) | −0.004 [−0.017, +0.008] | 0.24 |
| ngram+beh − beh | +0.025 [+0.008, +0.043] | 1.00 |
| hmm_hist+beh − hmm+beh | +0.017 [+0.007, +0.029] | 1.00 |

Across t:
- hmm_hist+beh − beh is significant at t = 10, 15, 30;
- hmm_hist+beh vs ngram+beh is within ±0.013 at every t, and no CI excludes 0.

AUROC at t=10: behaviour .681, hmm+beh .685, **hmm_hist+beh .703**, **ngram+beh .707**.

Stopping the riskiest 10% at t=10:

| method | successes lost | compute saved |
|---|---|---|
| behaviour | 3.4% | 16.5% |
| hmm_hist+beh | **2.3%** | 18.1% |
| ngram+beh | 2.8% | 18.5% |

Notes:
- `hmm_hist+behavior` reproduces the pre-protocol val numbers exactly (.703 at t=10). Its
  HMM is fitted on `hmm_train` with the same settings and seed as `03_train_hmm.py`, so
  it is the same model.
- `behavior` now trains on 2× the data (all train vs clf_train only), and its val AUROC
  barely moved (.680 → .681). Behaviour features are not data-limited.

### Item 7 verdict

- **Primary claim confirmed** in CV (+0.014) and val (+0.021): trap-history HMM features
  improve early failure prediction over behaviour features.
- **Secondary claim not supported**: the HMM features are **equivalent** to a plain
  unigram + bigram summary (CV: n-gram slightly better at t=20; val: a tie everywhere).
- The honest statement for the report: *the HMM matches the best simple sequence
  baseline in prediction, and additionally yields named, reproducible failure modes.*
- Whether the HMM adds anything **on top of** n-grams, and whether the tie survives an
  equal data budget, is item 7b.

