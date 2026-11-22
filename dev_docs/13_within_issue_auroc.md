# 13 — Within-issue AUROC: run-level vs issue-level signal (2026-11-20)

Checklist 7e.

## 1. Why

Every issue has about 22 runs, and issues differ hugely in difficulty: many are never
solved, some always are. **Pooled AUROC compares every failing run with every successful
run, from any issue.** A model gets credit for ranking runs of *hard issues* above runs of
*easy issues*, even if it can't tell a good run from a bad run on the same issue.

That isn't leakage. Our splits are grouped by issue, so the model never saw the issue.
Behaviour simply reveals difficulty: hard issues produce long searches and many errors.
But it's a different claim from "this run fell into a trap", which is what our
explanations are about.

The question was raised by recent work on this same corpus: EsfandyariDoulabi et al.,
arXiv 2610.05572 (Oct 2026), "Disentangling Task Difficulty from Run-Level Failure in
Agent Failure Prediction". They report within-task AUROC of trajectory features of
**0.517 / 0.543 / 0.599 / 0.653 at k = 2 / 5 / 10 / 20 turns**, and pooled AUROC 0.945 for
a task-difficulty oracle. Also arXiv 2611.08285 and 2610.35971.

## 2. What changed

| Change | Where |
|---|---|
| `weighted_auroc_within(score, y, W, groups)`: AUROC over pairs of runs **from the same issue only**, vectorised and bootstrap-weighted. A group drawn c times counts c² (the product of its runs' weights) | `evaluate.py` |
| New metric **`auroc_wi`** in `METRICS`, so it appears in `metrics.csv` (with CI), in `paired.csv` (`d_auroc_wi` with CI) and in the printed report | `evaluate.py` |
| `n_issues_mixed`: issues with both outcomes among the cohort's runs. Only these contribute to `auroc_wi` | `evaluate.py` |
| Reference row **`oracle:issue_difficulty`**: p_fail = the issue's fail rate over its runs (uses held-out labels; **a reference, not a model**). Its within-issue AUROC is exactly 0.5 by construction; its pooled AUROC shows how much of a pooled score difficulty alone explains. Slightly optimistic, since each run's own label is in its issue's rate. Added to `metrics.csv` only (not to predictions, pairs or the trade-off) | `evaluate.py`, `runner.py` |
| CIs ignore NaN draws without a warning (`_ci`); all-NaN gives NaN | `evaluate.py` |

Within issue is automatically within fold, since an issue sits in exactly one fold.

Details:
- **Acting model within an issue.** Runs of one issue come from different acting models
  (70B/8B/405B), and features are z-scored per model. So `auroc_wi` still contains a
  little acting-model signal: `context_only`, which is constant per issue before scaling,
  gets 0.512 instead of 0.5. With 93% of runs from 70B, this is small.
- **What the primary endpoint is now.** It stays pooled AUROC (`docs/PROTOCOL.md`).
  `auroc_wi` is a secondary metric until the user decides otherwise.

## 3. Nothing solid broke

- Old metrics reproduced exactly. `results/confirm_trap_features/cv`, recomputed at t=10
  with folds attached as the runner does: max |diff| = **0.0** for auroc, auprc_success
  and brier.
- **Gotcha found while checking:** CV `predictions.parquet` has no `fold` column (the
  runner adds it at scoring time). Scoring it without folds gives the biased pooled AUROC
  of `dev_docs/10`. Use `--rescore` or attach folds with `load_folds`.
- New test: `test_within_issue_auroc_brute_force_and_oracle`. It checks against a
  brute-force pair count, with ties and bootstrap weights; an issue-constant score gives
  exactly 0.5; the oracle has auroc_wi = 0.5 and a high pooled AUROC. 104 tests pass;
  pyflakes is clean.
- Speed: 0.36 s per 250 bootstrap draws on 40k rows (pooled AUROC: 0.28 s).

## 4. First results (existing CV predictions, alive cohort)

t = 10; 540 of 2,494 issues have both outcomes among runs still alive:

| method | pooled AUROC | within-issue AUROC |
|---|---|---|
| context_only | .521 | .512 |
| behavior | .664 | .593 |
| hmm+behavior | .663 | .583 |
| hmm_hist+behavior | .679 | .584 |
| ngram+behavior | .682 | .598 |

Our within-issue ~0.59 matches the 0.599 reported in 2610.05572 at 10 turns.

Paired differences (300 issue resamples, alive):

| comparison | t | pooled Δ | within-issue Δ |
|---|---|---|---|
| hmm_hist+beh − behavior | 10 | **+.014 [+.002, +.025]** | −.010 [−.027, +.007] |
| hmm_hist+beh − behavior | 30 | **+.057 [+.035, +.079]** | +.036 [−.008, +.072] |
| ngram+beh − behavior | 10 | **+.018 [+.008, +.028]** | +.004 [−.011, +.022] |
| ngram+beh − behavior | 30 | **+.070 [+.049, +.089]** | +.038 [−.012, +.082] |
| hmm_hist+beh − ngram+beh_clfdata (equal data) | 10 | −.000 [−.008, +.008] | −.010 [−.023, +.008] |
| hmm_hist+beh − ngram+beh_clfdata (equal data) | 30 | **+.022 [+.001, +.039]** | +.026 [−.025, +.083] |

**Reading:**
- At t = 10, the HMM features' gain over behaviour (the confirmed primary claim of
  `dev_docs/10`) is **issue-level**. Within an issue it's −0.010 with a CI spanning 0. The
  HMM history helps tell hard issues from easy ones early, not bad runs from good runs.
- The run-level signal of *all* our models at t = 10 is small: about 0.59, against 0.66–0.68
  pooled.
- By t = 30 the sequence features (HMM or n-gram) gain about +0.04 within issue too, but
  with few mixed issues left the CIs include 0. Run-level signal appears later in a run.
  That fits 2610.05572 (0.65 at 20 turns).
- The confirmed claim stays true as stated (pooled AUROC was the pre-declared endpoint).
  But the report must say what it means: "predicts which runs will fail, mostly by
  recognising hard issues early".

## 5. What to do

- Re-score saved results so `metrics.csv` and `paired.csv` carry `auroc_wi`:
  `--rescore` on `confirm_trap_features` (cv, val), `diag_hmm_vs_ngram` (cv) and
  `hmm_full_data` (cv, once it finishes; that run imported the old harness).
- Every model comparison from now on reports pooled **and** within-issue AUROC.
