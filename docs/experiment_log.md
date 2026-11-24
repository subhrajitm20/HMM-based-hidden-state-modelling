# Experiment log

One entry per experiment, in the order they were run. Each entry gives the
question, the setup, the outcome, what we concluded and why the next experiment
followed. All numbers are on **val** unless marked otherwise. **test has not been
touched.**

Started 2026-11-23. Entries E0–E6 were written up afterwards from the result
files, commit messages and session notes. Their numbers were checked against
`results/`.

## Index

| # | Experiment | Status | Result in one line |
|---|---|---|---|
| E0 | Parser validation (rounds 1–2) | done | 9 rule fixes; 2.75% of steps changed symbol |
| E1 | K grid 4–12 | superseded by E2 | val LL still rising at K=12, the edge of the grid |
| E2 | K grid 14/16/20 + mode distinctness | done | K=14: the largest K with no rare or duplicate modes |
| E3 | Refit K=14 on all hmm_train + interpretation | done | 14 named modes; 7 sticky loops, mostly in failed runs |
| E4 | Early prediction v1 (4 feature sets) | superseded by E5 | HMM ≈ hand-made counts; HMM + counts slightly best |
| E5 | HMM memory features + issue bootstrap CIs + Markov baseline | done | HMM + counts beats counts at t=10, 15; HMM = Markov |
| E6 | Class-conditional HMM / Markov (generative classifier) | done | No gain; HMM still = Markov |
| E7 | Within-issue evaluation | done | Before step 10 almost all signal is "which issue"; after it, real but modest per-run signal; HMM adds nothing |
| E8 | Loop-alarm evaluation | planned | — |

## Fixed setup (applies to every entry)

- **Data.** nebius/SWE-agent-trajectories, all 12 shards. After parsing:
  79,929 runs, 3,591 issues, 16.8% solved. Agent models: llama-70b (most runs),
  llama-8b, llama-405b.
- **Symbols.** Each step is one of 10 symbols: action
  (inspect / edit / test / submit / other) × (ok / err). Rules are in
  `src/hmm_agents/parsing.py` and `docs/parser_decisions.md`.
- **Splits.** Every run of an issue stays in one split; issues are stratified by
  solve rate.

  | split | runs | issues | solved | median steps |
  |---|---|---|---|---|
  | hmm_train | 27,016 | 1,258 | 16.7% | 17 |
  | clf_train | 28,326 | 1,257 | 17.1% | 17 |
  | val | 12,001 | 538 | 16.1% | 18 |
  | test | 12,586 | 538 | 16.7% | 17 |

- **HMM.** Categorical emissions, written from scratch in NumPy
  (`src/hmm_agents/hmm.py`), fitted with Baum-Welch:

  | setting | value |
  |---|---|
  | random restarts | 5 |
  | max EM iterations | 100 |
  | tolerance | 1e-4 |
  | pseudocount | 0.01 |
  | max run length in training | 150 steps |

- **Early prediction.**
  - **What is used.** Only steps 1..t, and only runs with more than t steps.
    Prediction uses the forward (filtering) recursion only. Viterbi and
    smoothing are for interpretation.
  - **Classifier.** Logistic regression (C=1, balanced class weights) trained
    on clf_train.
  - **Features.** Z-scored within each agent model. The agent's name is never
    a feature.
  - **Metrics.** Positive class = failure; we report AUROC and AUPRC.
  - **Prefix lengths.** t ∈ {3, 5, 10, 15, 20, 30}.

---

## E0 — Parser validation

- **Date:** 2026-11-21/22
- **Files:** `docs/parser_validation_round1.md`, `docs/parser_decisions.md`
- **Commit:** 7b77912

**Question.** Do the hand-written rules turn raw agent steps into the right symbols?

**Setup.**
- Round 1: 20 runs from shard 0 (seed 0), every step marked by hand.
- The fixes were then measured on the first 3,000 runs of shard 0 (81,088 steps).
- Round 2: a new sheet, checked by hand.

**Outcome.**
- Round 1 found 9 rule changes (5 marked by hand, 4 surfaced while checking
  the first 5). Examples: running the repo's own program counts as `test`;
  timeouts, shell errors and `ERROR` lines count as errors.
- 2,227 steps (2.75%) changed symbol.
- Round 2 was judged almost correct, with no further marks.

**Known limitation.** A script that runs to the end is `ok` even if a command
inside it failed.

**Inference.** The symbols are reliable enough to model.

**Next.** Download all shards, preprocess, fit HMMs.

---

## E1 — K grid 4–12

- **Date:** 2026-11-22
- **Script:** `scripts/03_train_hmm.py`

**Question.** How many hidden modes (K) does the data support?

**Setup.**
- Fit K ∈ {4, 6, 8, 10, 12} on a sample of 8,000 hmm_train runs (205,011 steps).
- Score validation log-likelihood (LL) per step and BIC.

**Outcome.**

| K | val LL/step | BIC |
|---|---|---|
| 4 | −1.2713 | 536,036 |
| 8 | −1.1063 | 464,727 |
| 12 | −1.0627 | 449,489 |

Both criteria were still improving at K=12, the largest K tried.

**Inference.**
- The edge of the grid was selected, so we don't know where the curve flattens.
- Validation LL alone keeps rewarding more modes. With this much data
  (about 200k steps), overfitting shows up as modes that duplicate each other or
  are almost never used, not as a drop in validation LL.

**Next.** Extend the grid, and judge K by mode distinctness as well (E2).

---

## E2 — K grid 14/16/20 and mode distinctness

- **Date:** 2026-11-22/23
- **Scripts:** `03_train_hmm.py`, `03b_compare_k.py`
- **Results:** `results/hmm_selection.csv`, `results/k_comparison.csv`
- **Commit:** 665a297

**Question.** Where do extra modes stop being distinct and useful?

**Setup.**
- Same sample as E1, adding K ∈ {14, 16, 20}.
- For each K, three checks:
  - **Rare modes.** Modes with under 1% of Viterbi steps on val.
  - **Near-duplicate pairs.** Pairs whose emission Hellinger distance is below
    0.15 and whose stay probabilities differ by less than 0.1.
  - **Usefulness.** HMM-only failure AUROC, averaged over t.

**Outcome.**

| K | val LL/step | rare modes | closest pair (Hellinger) | duplicate pairs | mean AUROC |
|---|---|---|---|---|---|
| 12 | −1.0627 | 0 | 0.32 | 0 | 0.636 |
| 14 | −1.0335 | 0 | 0.13 | 0 | 0.642 |
| 16 | −1.0155 | 1 | 0.08 | 0 | 0.644 |
| 20 | −0.9883 | 2 | 0.03 | 1 | 0.649 |

**Inference.**
- AUROC barely moves with K (0.62–0.65 across the whole grid).
- K=16 adds a rare mode, and K=20 adds rare modes and a duplicate pair.
- K=14 is the largest K whose modes are all used and all distinct.

**Decision.** K=14, fixed by hand in the config (`hmm.n_states: 14`).

**Next.** Refit K=14 on all hmm_train runs and interpret the modes.

---

## E3 — K=14 refit and interpretation

- **Date:** 2026-11-23
- **Scripts:** `03_train_hmm.py --skip-grid`, `04_interpret.py`
- **Results:** `results/hmm_final.json`, `state_occupancy.csv`,
  `transition_diff.csv`, `example_runs.txt`
- **Write-up:** `docs/hmm_modes.md`
- **Commits:** 665a297, 64ea3f0

**Question.** What are the 14 modes, and do they differ between failed and solved runs?

**Setup.** Refit on all 27,016 hmm_train runs (690,545 steps).

**Outcome.**
- **Fit.** Train LL/step −1.0444, val LL/step −1.0263, 72 EM iterations.
- **Modes.**
  - Seven normal-work modes: first edit, clean edit, run once, wrap-up,
    reading code, hit-or-miss searching, check after a run.
  - Seven sticky loops (stay probability ≥ 0.9), each overrepresented in
    failed runs:

    | loop | share in failed vs solved |
    |---|---|
    | stuck searching | 22× |
    | lost searching | 14× |
    | editing without progress | 5× |
    | off-script commands | 3.9× |
    | broken-edit loop | 3.7× |
    | run-and-search loop | 3.2× |
    | broken-command loop | 1.9× |

- **Stability.** 9 of the 14 modes matched between the 8,000-run and full fits.

**Inference.** The HMM finds interpretable behaviour modes, and the loop modes
are strongly tied to failure. This is the strongest qualitative result so far.

**Next.** Test whether the modes predict failure early (E4).

---

## E4 — Early prediction v1

- **Date:** 2026-11-23
- **Script:** `05_early_prediction.py` (first version)

**Question.** Do HMM features from the first t steps predict failure?

**Setup.** Four feature sets:

| set | features |
|---|---|
| context_only | issue length |
| behavior | hand-made counts: errors, error streak, repeats, files viewed/edited, action shares, ... |
| hmm | filtered belief at step t + prefix LL per step |
| hmm+behavior | hmm + behavior |

(The "hmm" set here is called `hmm_snapshot` from E5 on.)

**Outcome (AUROC).**

| t | context | behavior | hmm | hmm+behavior |
|---|---|---|---|---|
| 3 | .564 | .600 | .601 | .610 |
| 5 | .565 | .637 | .612 | .642 |
| 10 | .561 | .673 | .666 | .684 |
| 15 | .551 | .676 | .660 | .685 |
| 20 | .549 | .707 | .663 | .704 |
| 30 | .527 | .712 | .651 | .687 |

**Inference.**
- Early behaviour does predict failure, well above issue length.
- HMM alone is close to the counts, but falls behind for t ≥ 20.
- Adding the HMM gives +0.005 to +0.011 at t ≤ 15, but there are no error bars.
- The HMM features only describe the belief **at** step t, so a loop the agent
  was in and then left is forgotten.

**Next (E5).**
1. Give the HMM features memory.
2. Add error bars.
3. Add the obvious rival without hidden states: a Markov chain.

---

## E5 — Memory features, issue-level CIs and Markov baseline

- **Date:** 2026-11-23
- **Scripts:** `05_early_prediction.py`, `05b_bootstrap_ci.py`
- **Results:** `results/early_prediction_val.csv`, `early_prediction_ci_val.csv`,
  `early_prediction_diff_val.csv`
- **Commit:** 12a0be2

**Questions.**
1. Does memory of earlier beliefs help?
2. Is the HMM gain over counts real?
3. Do hidden states beat a plain symbol-to-symbol model?

**Setup.**
- **Memory features.** The mean filtered belief over steps 1..t (expected
  share of time in each mode), plus the highest probability, over steps 1..t,
  of being in any sticky loop.
- **Markov baseline.** A first-order Markov chain fitted on the same hmm_train
  runs. Features: last symbol, symbol shares, LL per step, repeat rate.
- **Confidence intervals.** Resample the 538 val issues (not runs) 1,000 times,
  because runs of one issue are correlated. All feature sets are scored on each
  resample, so differences are paired.
- **Seven feature sets:** context_only, behavior, markov, hmm_snapshot,
  hmm (snapshot + memory), markov+behavior, hmm+behavior.

**Outcome (AUROC; 95% CIs about ±0.04).**

| t | behavior | markov | hmm | markov+beh | hmm+beh |
|---|---|---|---|---|---|
| 3 | .600 | .607 | .602 | .612 | .609 |
| 5 | .637 | .624 | .625 | .647 | .648 |
| 10 | .673 | .670 | .670 | .690 | .696 |
| 15 | .676 | .665 | .665 | .690 | .694 |
| 20 | .707 | .670 | .684 | .705 | .714 |
| 30 | .712 | .708 | .672 | .714 | .711 |

- **hmm+behavior − behavior** is significant at t=10 (+0.023 [+0.005, +0.039])
  and t=15 (+0.018 [+0.001, +0.035]), and not elsewhere.
- **hmm − markov**, and **hmm+behavior − markov+behavior**, are never significant.
- **Memory over snapshot** adds +0.013 to +0.022 for t ≥ 5, not significant.

**Inference.**
- The HMM adds a small, real amount to the counts mid-run.
- The plain Markov chain adds the same amount, so the *hidden* layer isn't
  earning its place for prediction.
- Possible reason: the modes are learned without labels, so they model what
  is common, not what separates failed from solved runs.

**Next.** Train the models directly on the two classes (E6).

---

## E6 — Class-conditional models (generative classifier)

- **Date:** 2026-11-23
- **Scripts:** `06_class_conditional.py`, `05b_bootstrap_ci.py --tag cc`
- **Results:** `results/cc_prediction_val.csv`, `cc_prediction_ci_val.csv`,
  `cc_prediction_diff_val.csv`
- **Models:** `models/cc_{hmm,markov}_{failed,solved}.npz`
- **Commit:** 332df9f

**Question.** If one HMM is fitted on failed runs and one on solved runs, does
the hidden layer finally beat the Markov chain?

**Setup.**
- One K=14 HMM and one Markov chain per outcome, fitted on hmm_train only, so
  the classifier on clf_train never sees in-sample likelihoods.
- Score = log P(prefix | failed) − log P(prefix | solved) (the log-likelihood ratio).
- The label only decides the training runs; it is never an input. This is a
  generative classifier, not "label as a feature".
- The score was evaluated three ways:
  - raw (`*_raw`);
  - with issue length, through logistic regression;
  - added to the counts.

**Outcome.**
- **Fit.** The HMMs model the sequences far better than the Markov chains:

  | class | runs | HMM LL/step | Markov LL/step |
  |---|---|---|---|
  | failed | 22,502 | −1.028 | −1.222 |
  | solved | 4,514 | −1.057 | −1.247 |

- **AUROC (t = 3 / 5 / 10 / 15 / 20 / 30).**

  | set | t=3 | t=5 | t=10 | t=15 | t=20 | t=30 |
  |---|---|---|---|---|---|---|
  | cc_hmm_raw | .559 | .591 | .635 | .625 | .615 | .639 |
  | cc_markov_raw | .546 | .607 | .661 | .640 | .648 | .628 |
  | cc_hmm+behavior | .600 | .638 | .681 | .687 | .701 | .708 |
  | cc_markov+behavior | .607 | .644 | .688 | .685 | .711 | .710 |

- **cc_hmm_raw − cc_markov_raw** is never significant, and is mostly negative.
- **cc_hmm** (supervised) is significantly worse than the unsupervised **hmm**
  features at t=15 (−0.037) and t=20 (−0.063).
- **cc_hmm+behavior − behavior** is not significant (−0.006 to +0.011).

**Inference.**
- A better sequence model doesn't make a better classifier.
- The structure the HMM captures (reading, editing, running) is shared by
  failed and solved runs and cancels in the ratio.
- The solved model has about a fifth of the training runs (4,514 vs 22,502),
  which adds noise.
- This fits the general result that discriminative classifiers beat
  generative ones when data is plentiful (Ng & Jordan, 2002).

**Next.** Before trying more models, check what the AUROC actually measures:
does the model read the agent's behaviour, or just recognise hard issues (E7)?

---

## E7 — Within-issue evaluation

- **Date:** 2026-11-23
- **Scripts:** `scripts/07_within_issue.py --tag early`, then `--tag cc`
- **Results:** `results/early_within_issue_val.csv`,
  `early_within_issue_diff_val.csv`, `cc_within_issue_val.csv`,
  `cc_within_issue_diff_val.csv`
- **Commit:** not yet committed

**Question.** Ordinary AUROC compares failed and solved runs mostly from
*different* issues. A model can score well just by spotting hard issues, without
saying anything about how a given run is going. How much signal remains when
the issue is held fixed?

**Setup.**
- No model is refitted; the E5/E6 predictions are re-scored on different pairs.
- **Within-issue AUROC** = the share of (failed, solved) pairs *from the same
  issue* in which the failed run gets the higher risk score. Ties count half;
  pairs are pooled over issues. 0.5 is chance.
- Four variants, from loosest to strictest:

  | variant | which pairs count |
  |---|---|
  | all | every (failed, solved) pair: the ordinary AUROC |
  | mixed_issues | ordinary AUROC, using only issues that have both outcomes |
  | within_issue | pairs from the same issue |
  | within_issue_model | pairs from the same issue and the same agent model |

- CIs come from resampling issues, 1,000 times.
- **Sample.** Only 117 of the 538 val issues have both solved and failed runs:
  5,057 runs and 39,654 same-issue pairs at t=3. This shrinks to 86 issues
  (3,670 pairs) at t=20 and 44 issues (792 pairs) at t=30.
- **Sanity check.** Issue length (context_only) is the same for every run of an
  issue, so it must score exactly 0.500 within issue and model. It does.
- `pair_counts` is tested against a brute-force count in `tests/test_features.py`.

**Outcome (AUROC; within-issue values with 95% CIs).**

| t | behavior: all | behavior: mixed | behavior: within | hmm: within | markov+beh: within | hmm+beh: within |
|---|---|---|---|---|---|---|
| 3 | .600 | .558 | .530 [.499, .560] | .530 | .528 | .533 [.503, .561] |
| 5 | .637 | .578 | .529 [.501, .558] | .529 | .531 | .542 [.509, .572] |
| 10 | .673 | .630 | .599 [.566, .632] | .575 | .594 | .592 [.556, .626] |
| 15 | .676 | .647 | .608 [.562, .647] | .595 | .625 | .628 [.579, .666] |
| 20 | .707 | .682 | .659 [.602, .708] | .601 | .660 | .661 [.600, .709] |
| 30 | .712 | .691 | .674 [.587, .750] | .580 | .674 | .648 [.571, .732] |

- **Within the same issue *and* agent model**, results are nearly the same:
  behavior gives .499 / .519 / .590 / .600 / .657 / .677.
- **Paired differences within issue.** None are significant:
  - hmm+behavior − behavior: −0.006 to +0.020. E5's significant t=10 gain
    disappears (−0.006 [−0.026, +0.010]).
  - hmm − markov: −0.064 to +0.019.
- **Class-conditional within issue.** Not significantly different from Markov
  or from the counts:
  - cc_hmm_raw − cc_markov_raw: −0.045 to −0.007.
  - cc_hmm+behavior − behavior: −0.008 to +0.013.
  - The one asterisk in the output, cc_hmm+behavior − behavior at t=3 within
    issue and model (+0.009), is a single hit among more than 100 paired comparisons; I
    treat it as noise.

**Inference.**
1. **Up to step 5, the "early" signal is almost entirely about the issue.**
   Ordinary AUROC .60–.65, within-issue .53–.54 (CI touching 0.5). The first few
   steps tell you how hard the issue is, not how this run is going.
2. **From step 10 on there is real per-run signal**, and it grows with t: .60 at
   t=10 to about .66 at t=20. The hand-made counts carry it.
3. **The drop happens in two stages.** At t=10, restricting to issues with both
   outcomes takes .673 to .630; comparing only within those issues takes it to .599.
   Of the counts' ordinary AUROC above 0.5, only 20–30% survives with the issue
   held fixed at t ≤ 5, against 57–82% at t ≥ 10.
4. **The HMM adds nothing within issue**, and HMM alone falls behind the counts
   as t grows (not significant, but consistently). E5's mid-run gain was at least
   partly the HMM recognising issue type.
5. **The agent model is not the confound.** Within issue and model ≈ within
   issue, partly because 94% of val runs are llama-70b.

**Caveats.**
- Only 117 issues, and very few at t=30, so the CIs are wide.
- The classifiers were trained to separate runs across issues. A model trained
  on within-issue contrasts (for example, features centred within issue) might
  do better; that is a separate experiment.

**Where this leaves the project.**

| claim | supported? |
|---|---|
| The HMM finds interpretable modes, incl. sticky loops strongly tied to failure | yes (E3) |
| The HMM is a much better sequence model than a Markov chain | yes (E6: −1.03 vs −1.22 LL/step) |
| Early behaviour predicts failure | yes, but up to step 5 that is mostly issue difficulty (E7) |
| Per-run signal, issue held fixed | yes from t ≥ 10 (.60 → .66), carried by the counts |
| Hidden modes beat a Markov chain for prediction | no, in every test (E5, E6, E7) |
| HMM features add to the counts | across issues only, t=10/15 (E5); not within issue (E7) |

**Next.** E8, the loop-alarm evaluation (postponed by the user). Raise an alarm
when the filtered belief says the agent has entered a sticky loop, and measure
how often an alarmed run fails, how many failing runs ever alarm, and how many
steps before the end the alarm fires. Compare it with a simple "same symbol n
times in a row" rule. This asks *when* the agent gets stuck, the question the
HMM is built for, instead of fixed-t ranking. It should also be checked within
issue.
