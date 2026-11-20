# 12 — HMM vs n-gram diagnostics (checklist 7b, CV only) (2026-11-19)

`configs/experiments/diag_hmm_vs_ngram.yaml`, `--mode cv`. These are diagnostics, not
claims, so there's no val run. All numbers: alive cohort, within-fold AUROC, paired
issue-bootstrap 95% CI.

Background (`dev_docs/10`): `hmm_hist+behavior` beat `behavior`, but tied with or lost to
`ngram+behavior`. There was a confound: the n-gram LR trains on all train runs (~44k per
fold), while the HMM model's LR trains on `clf_train` only (~22k). The other half fits the
HMM.

## AUROC

| t | behavior | ngram+beh | ngram+beh (clf data) | ngram3+beh | hmm_hist+beh | hmm_hist+ngram+beh |
|---|---|---|---|---|---|---|
| 3 | .600 | .608 | .603 | .608 | .604 | .602 |
| 5 | .648 | .653 | .650 | .652 | .656 | .654 |
| 10 | .665 | .683 | .680 | .683 | .680 | .680 |
| 15 | .668 | .698 | .689 | .696 | .688 | .692 |
| 20 | .681 | .721 | .705 | .717 | .699 | .706 |
| 30 | .678 | .747 | .713 | .727 | .735 | .732 |

Trigrams kept (present in ≥ 1% of training prefixes): 13 / 41 / 70 / 86 / 100 / 112 at
t = 3 / 5 / 10 / 15 / 20 / 30.

## Q1: was the n-gram's edge a data effect? **Yes.**

| t | ngram (all data) − ngram (clf data) | **hmm_hist+beh − ngram+beh (clf data)**, equal data |
|---|---|---|
| 3 | +.005 [−.001, +.011] | +.001 [−.002, +.005] |
| 5 | +.004 [−.001, +.008] | **+.006 [+.001, +.012]** |
| 10 | +.003 [−.002, +.009] | −.000 [−.007, +.008] |
| 15 | **+.010** [+.004, +.016] | −.001 [−.011, +.010] |
| 20 | **+.016** [+.008, +.025] | −.006 [−.017, +.006] |
| 30 | **+.034** [+.020, +.049] | **+.022 [+.001, +.041]** |

- Doubling the n-gram model's data buys +0.010 to +0.034 at t ≥ 15. Its 156 features are
  data-hungry, and data matters most at large t, where few successes remain. That
  accounts for the whole edge seen in `10`.
- **With equal data, the HMM ties with n-grams at t ≤ 20 and beats them at t = 5 and
  t = 30.**

## Q2: does the HMM add anything on top of n-grams? **Little; only for long runs.**

The pair as configured (`ngram+beh` → `hmm_hist+ngram+beh`) is confounded the same way
(−0.015 at t=20 is the data handicap). The fair comparison, with the same LR data, was
computed from the saved predictions with `compare.py`:

| t | hmm_hist+ngram+beh − ngram+beh (clf data) | hmm_hist+ngram+beh − hmm_hist+beh |
|---|---|---|
| 3 | −.001 [−.004, +.003] | −.002 [−.005, +.001] |
| 5 | +.004 [+.000, +.008] | −.002 [−.006, +.002] |
| 10 | −.000 [−.004, +.004] | +.000 [−.006, +.006] |
| 15 | +.003 [−.001, +.008] | +.004 [−.004, +.012] |
| 20 | +.001 [−.007, +.008] | +.007 [−.002, +.016] |
| 30 | **+.019 [+.007, +.031]** | −.002 [−.017, +.012] |

- The HMM adds nothing over n-grams at t ≤ 20. It adds **+0.019 at t = 30**: on long
  runs, the latent trap structure carries information that symbol pairs don't.
- N-grams add nothing over the HMM at any t. **The HMM history features subsume the
  n-gram information.** The reverse holds only up to t = 20.

## Q3: does longer-range order (trigrams) help? **No.**

`ngram3+beh − ngram+beh`: within ±0.004 at t ≤ 20, and **−0.020 [−0.030, −0.009] at
t = 30** (overfitting: 112 extra features). Longer-range symbol order adds no predictive
signal here (`docs/PROGRESS.md` Q4 for scope).

## What it means

1. **At an equal data budget, the HMM is at least as good as the best simple sequence
   baseline**, and slightly better at t = 5 and on long runs (t = 30). The earlier
   "n-gram beats HMM" came from the data budget, not the features.
2. HMM history features are a **compact superset** of the n-gram signal: 8 states × 3 + 2
   = 26 features, against 156 for n-grams, and they're interpretable.
3. **The HMM model's real weakness is its data budget.** Its LR sees half the data, and
   n-grams show that matters at large t (+0.034). Fixing that is item 7c.
4. **Simpler 7c than cross-fitting:** the HMM is *unsupervised* (it never sees labels), so
   fitting it on all train runs and then the LR on the same runs can't leak the outcome.
   The only risk is mild optimism from the HMM fitting those particular sequences, which
   is small for ~150 parameters on ~200k steps. That avoids the state-alignment problem
   of cross-fitting entirely. Plan:
   - add an `hmm.fit_on: all` option and compare it with the current split in CV;
   - cross-fit only if that shows signs of optimism.

Multiple comparisons: these are 5 pairs × 6 t of diagnostics. Single significant cells
(e.g. +0.006 at t = 5) should be read as hints. The consistent patterns (the data effect
growing with t, trigrams not helping) are the findings.
