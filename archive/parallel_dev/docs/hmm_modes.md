# HMM modes (K = 14)

Names for the hidden states of the final model, `models/hmm_K14_full.npz`
(copied to `models/hmm_best.npz`): K = 14, trained on all 27,016 `hmm_train`
runs (690,545 steps), val log-likelihood −1.0263 per step.

**State numbers are arbitrary.** Refitting (different data, seed or K) permutes
them, so these names belong to this model file only. After a refit, match states
by emission similarity before reusing the names.

## How the names were chosen

From the model alone, without success labels: what each state emits (row of B),
how long it stays (average stay = 1 / (1 − A[k,k])), and where it goes next (row
of A). Failed/solved shares come from `results/state_occupancy.csv`
(`04_interpret.py`): the fraction of a run's steps Viterbi assigns to the state,
averaged over failed and over solved runs in clf_train + val.

## Normal work: short visits

| State | Name | Family | Emits | Avg stay (steps) | Usually goes to | Failed | Solved | Failed ÷ solved |
|---|---|---|---|---|---|---|---|---|
| S3 | First edit | editing | edit+ok .89, edit+err .10 | 1.4 | S9 .49, S7 .14 | 8.3% | 10.5% | 0.8 |
| S9 | Clean edit | editing | edit+ok .99 | 1.0 | S8 .95 | 15.5% | 21.0% | 0.7 |
| S8 | Run once | running | test+err .59, test+ok .26, submit .13 | 1.0 | S9 .59, S2 .26, S12 .08 | 14.5% | 20.5% | 0.7 |
| S7 | Wrap-up | running | edit+ok .35, test+ok .24, submit .16, test+err .10 | 6.4 | S12 .09 | 4.7% | 3.9% | 1.2 |
| S5 | Reading code | exploring | inspect+ok .97 | 5.0 | S3 .07 | 27.1% | 25.7% | 1.1 |
| S12 | Hit-or-miss searching | exploring | inspect+ok .50, inspect+err .47 | 2.5 | S5 .36 | 6.4% | 4.9% | 1.3 |
| S2 | Check after a run | exploring | inspect+ok .59, edit+err .35 | 2.3 | S9 .41 | 8.0% | 10.0% | 0.8 |

Start probabilities: S3 .48 (usually `create reproduce.py`), S5 .26, S12 .25.
The core of a normal run is the S9 → S8 → S9 edit-then-run cycle.

## Sticky loops: rarely entered (≤ 0.03 per step), then hard to leave

| State | Name | Emits | Stays | Avg stay (steps) | Failed | Solved | Failed ÷ solved |
|---|---|---|---|---|---|---|---|
| S6 | Stuck searching | inspect+ok .54, inspect+err .46 | .995 | 219 | 2.4% | 0.1% | 22 |
| S4 | Lost searching | inspect+err .99 | .992 | 125 | 0.9% | 0.1% | 14 |
| S13 | Editing without progress | edit+ok .71, test+err .19, edit+err .07 | .984 | 62 | 1.4% | 0.3% | 5.0 |
| S1 | Off-script commands | other+ok .53, edit+ok .15, other+err .12 | .968 | 31 | 0.7% | 0.2% | 3.9 |
| S10 | Broken-edit loop | edit+err .97 | .921 | 13 | 8.3% | 2.3% | 3.7 |
| S0 | Run-and-search loop | test+err .45, test+ok .33, inspect+ok .14 | .982 | 57 | 1.1% | 0.3% | 3.2 |
| S11 | Broken-command loop | other+err .57, inspect+ok .18, inspect+err .11 | .971 | 35 | 0.6% | 0.3% | 1.9 |

S10 is the only loop with a real exit: 0.06 per step back to S3 (first edit).

## Stability check

Compared with the K = 14 model fitted on the 8,000-run sample (`models/hmm_K14.npz`),
9 of the 14 states are essentially unchanged (emission Hellinger distance < 0.17,
similar stickiness and failed/solved shares), including S5, S9, S3, S10 and S4.
The other 5 are smaller states (each under 7% of a run's steps) that rearranged. The largest change: S6 became much
stickier (0.80 → 0.995) and almost exclusive to failed runs.
