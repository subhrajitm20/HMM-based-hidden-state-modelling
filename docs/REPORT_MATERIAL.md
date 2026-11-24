# Report material: the project's process, in order

Source material for writing the course report. Every finding is listed in the order it
happened, with the exact numbers and where they come from (dev_docs entry, result
folder, figure). The report describes the process, not only the final numbers: the dead
ends and corrections are part of the story. Keep this file current as results come in.

Conventions: AUROC at prefix t, alive cohort (runs still going after t steps), unless
stated. "CV" = 5-fold cross-validation inside the training issues; "val" = the one
pre-declared validation check. CIs are 95% issue-level bootstrap intervals; Δ is a paired
difference on the same resamples.

---

## 1. Data and the behavioural alphabet

- Dataset: nebius/SWE-agent-trajectories. After parsing: **79,929 runs on 3,591 issues,
  16.8% resolved**; about 22 runs per issue; median 17 steps. Acting models: Llama-3 70B
  (93%), 8B, 405B only.
- Each step → action ∈ {inspect, edit, test, submit, other, idle} × {ok, err} = **12
  symbols**.
- Parser audit: **145/150 hand-checked steps correct**. Fixes:
  - chained commands take the most active part (`cd repo && python reproduce.py` →
    test);
  - the repo's own CLI counts as test;
  - timeouts and bash errors count as err;
  - a new `idle` action for runs that stop working ("Waiting for further
    instructions"). Runs with an idle step succeed 5.6% of the time vs 16.8% overall.
- `exit_status` leaks the outcome, so it is never used as a feature.
- *Sources:* `dev_docs/02`, `docs/parser_validation.md`.

## 2. Fair splits (first methodological decision)

- Splits are **grouped by issue** (all ~22 runs of an issue in one split) and stratified
  by solve rate, then frozen in `configs/splits.csv`: hmm_train 1,257 / clf_train 1,256 /
  val 539 / test 539 issues.
- Test is locked behind a flag and logged.
- About 74% of val/test issues share a repository with training. A seen/unseen-repo
  cohort check showed no repository leakage (unseen-repo AUROC ≥ seen).
- *Sources:* `dev_docs/04`, `dev_docs/06`.

## 3. The HMM and the failure traps (the "explain why" half)

- Categorical HMM written from scratch, checked against brute force and hmmlearn. K = 8,
  10 random restarts.
- **EM is fragile:** only 1 of 10 restarts reaches the best optimum at K ≥ 6
  (`dev_docs/07`).
- Recurring trap states:
  - **broken-edit loop**: 6% success if entered;
  - **lost searching** (failed searches): 4%;
  - **can't run**: 8%;
  - **idle**: 3%, 0.5% of runs.
- Median entry at step 5–11; 57–69% of trapped runs end by running out of context.
- *Sources:* `dev_docs/05`; figures `results/figures/hmm_emissions.png`,
  `hmm_transitions.png`, `state_occupancy.png`.

## 4. Early prediction: the first attempts and what went wrong

| step | what we did | result | source |
|---|---|---|---|
| 4a | LR on behaviour features (15 hand-built prefix counts) | AUROC 0.59 → 0.71 (t = 3 → 30); beats issue length by +0.12–0.18 from t ≥ 10 | `dev_docs/05`, `06` |
| 4b | + current HMM state probabilities | **+0.003 [−0.010, +0.018] at t=10: nothing** | `dev_docs/06`, `results/baseline/val` |
| 4c | diagnosis | on long runs the HMM-only model got *worse* with more steps (.66 → .59 at t = 3 → 15): the features had **no memory** of past traps | `dev_docs/06` |
| 4d | calibration fix | balanced class weights made Brier worse than the prior; switching them off fixed calibration (Brier ≤ prior), AUROC unchanged | `dev_docs/07` |
| 4e | better HMM fit (10 restarts) | better likelihood, **no AUROC gain** | `dev_docs/07` |

## 5. Trap-history features: the first real HMM gain

- New features summarise the filtered state probabilities over the prefix: time spent in
  each state, whether it was ever likely, whether it was entered (≥ 3 steps), current
  dwell time, and switch rate (26 features at K = 8).
- Result (val, found by looking at val): **+0.018 / +0.023 / +0.022 / +0.043 over
  behaviour at t = 5/10/15/30**, paired CI > 0. The decline on long runs is fixed.
- Stopping the riskiest 10% at t = 10 loses 2.3% of successes (vs 3.4%) and saves 18%
  of the remaining compute.
- *Sources:* `dev_docs/08`, `results/trap_features/val`.

## 6. Making the comparison correct (protocol, runner, a bug)

- **Evaluation protocol** (`docs/PROTOCOL.md`):
  - primary endpoint AUROC at t = 10;
  - equal training data for every model;
  - development by CV inside train;
  - val only for pre-declared claims, test once;
  - at most 20 tuning configs per family;
  - 3 seeds for stochastic models.
- **Runner** (`dev_docs/09`): every model implements one interface and sees only a
  causal prefix view. An automatic **leakage check** perturbs steps after t, reorders
  runs and changes the batch, and requires identical predictions.
- **Bug found and fixed:** pooled out-of-fold AUROC in CV was biased downward. Each
  fold's model has its own intercept, anti-correlated with that fold's fail rate. Issue
  length alone scored 0.446 at t=30 (below chance). Fix: AUROC within folds. A good
  "process" example. *Source:* `dev_docs/10`.

## 7. Re-confirming the HMM gain properly, and the n-gram baseline

- **Re-confirmation** (CV, then val once):
  - `hmm_hist+behavior − behavior` at t=10: CV +0.014 [+0.001, +0.027]; **val +0.021
    [+0.006, +0.036]**. Confirmed.
- **A simple baseline matches it.** Symbol unigram + bigram counts with behaviour
  (`ngram+behavior`): the HMM ties it at every t on val (secondary claim not supported).
- **Why** (`dev_docs/12`, CV): the n-gram model had **twice the training data** (the HMM
  model split its data between the HMM and the classifier).
  - At equal data the HMM ties at t ≤ 20 and wins at t = 5 (+0.006) and t = 30
    (+0.022).
  - HMM features subsume n-grams (n-grams add nothing on top); trigrams hurt (−0.020 at
    t = 30).
- **Giving the HMM model all the data** (`dev_docs/14` §1, 3 seeds):
  - +0.005 at t=10 (CI > 0 in 2/3 seeds), +0.015 at t=20; no harm from in-sample HMM
    features;
  - it ties n-grams at every t; seed spread ≤ 0.007.
- *Figures:* `results/confirm_trap_features/{cv,val}/auroc_vs_t.png`,
  `results/diag_hmm_vs_ngram/cv/auroc_vs_t.png`, `results/hmm_full_data/cv/auroc_vs_t.png`.

## 8. Bad run or hard issue? (the most important evaluation finding)

- Pooled AUROC compares runs across issues, so a model scores well by recognising hard
  issues. A **difficulty oracle** (the issue's fail rate) gets **0.945 pooled**, and
  exactly 0.5 within issue. This matches arXiv 2610.05572 on this same corpus.
- **Within-issue AUROC** compares only runs of the same issue (540 of 2,494 issues have
  both outcomes at t=10).
- At t=10 every model drops to **≈ 0.59 within issue** (from 0.66–0.69 pooled); 0.65–0.70
  at t=30.
- **The HMM features' t=10 gain is issue-level:** pooled +0.014, within issue −0.010
  [−0.027, +0.007] (CV); val +0.021 pooled vs −0.009 [−0.044, +0.027] within.
- With the full data budget the HMM model gains +0.013 within issue at t=10 over the
  split version (CI > 0 in all seeds), and +0.03–0.07 over behaviour at t=30.
- **Message:** early in a run the signal is mostly "this issue is hard"; run-level signal
  appears later.
- *Sources:* `dev_docs/13`, `dev_docs/14` §1.

## 9. Comparing models (Phase 4)

### 9a. Classifiers and simple sequence models (`dev_docs/14` §5a)

| model | pooled@10 | within@10 | pooled@30 | within@30 | succ. lost (stop 10% at t=10) |
|---|---|---|---|---|---|
| behavior | .665 | .593 | .678 | .616 | 3.6% |
| ngram+behavior | .683 | .598 | .747 | .654 | 3.2% |
| hmm_hist+behavior (all data) | .685 | .596 | .746 | .668 | 3.4% |
| boosted trees, per t | .670 | .600 | .775 | .697 | 3.2% |
| **boosted trees, landmark (one model over all t)** | .685 | **.610** | .775 | .678 | **2.7%** |
| class-conditional Markov chain (order 1) | .650 | .568 | .685 | .567 | 3.8% |
| *issue-difficulty oracle* | *.945* | *.500* | *.950* | *.500* | |

- Trees help on long prefixes (+0.028 at t=30) and hurt on short ones (−0.014 at t=10).
- The landmark form fixes the early weakness (+0.016 at t=10).
- Against the HMM model the landmark trees are significantly better only at t ≥ 20, on
  pooled AUROC; within-issue differences are never significant.
- Markov-chain likelihood ratios are weaker than bigram counts + LR.

### 9b. Latent-state models (`results/zoo_hmm_family/cv`, 3 seeds; `dev_docs/14` §5b)

| model | pooled@3 | pooled@10 | within@10 | pooled@20 | pooled@30 | within@30 |
|---|---|---|---|---|---|---|
| ngram (alone) | .593 | .666 | .586 | .692 | .714 | .601 |
| hmm_hist (alone) | .593 | .674 | .588 | .702 | .737 | .661 |
| class-conditional HMM (alone) | .560 | .641 | .571 | .661 | .675 | .608 |
| LDS / Kalman (alone) | .593 | .634 | .576 | .643 | .639 | .563 |
| hmm_hist+behavior (HMM-LR) | .607 | .685 | .596 | .715 | .746 | .668 |
| class-conditional HMM + behavior | .601 | .670 | .596 | .690 | .700 | .633 |
| rich-alphabet HMM + behavior | .609 | .683 | .596 | .700 | .720 | .636 |
| HSMM + behavior | .608 | .684 | .592 | .716 | .755 | .685 |
| LDS + behavior | .604 | .666 | .585 | .688 | .692 | .608 |

Paired (3 seeds; "3/3" = CI excludes 0 in all seeds):
- HMM history alone − n-grams alone: +0.008 at t=10 (2/3), **+0.023 at t=30 (3/3)**.
- Class-conditional HMM − HMM history (alone): −0.033 / −0.062 at t=10/30 (3/3 worse).
  With behaviour: **−0.016 / −0.046 (3/3 worse)**. Outcome-specific transitions predict
  worse than shared states + history features.
- LDS − HMM history (alone): −0.041 / −0.099 (3/3 worse); with behaviour −0.019 / −0.054.
  The LDS adds only +0.014 over behaviour at t=30 (3/3), ~0 at t=10.
- Rich alphabet − HMM-LR: −0.002 at t=10 (n.s.), **−0.026 at t=30 (3/3 worse)**.
- HSMM − HMM-LR: −0.001 at t=10, +0.009 at t=30 (1/3). No real gain (see §11a, capacity
  control).

### 9d. Neural sequence models (Subhrajit, `dev_docs/15` on main; Omkar, branch `omkar`)

`zoo_neural` (CV, 3 seeds). The GRU is **the best model**:

| model | pooled@10 | within@10 | pooled@30 | within@30 |
|---|---|---|---|---|
| ngram+behavior | .683 | .598 | .747 | .654 |
| hmm_hist+behavior_all | .685 | .596 | .746 | .668 |
| mlp (prefix means, no order) | .679 | .596 | .689 | .633 |
| **gru** | **.701** | **.609** | **.776** | **.703** |
| gru + HMM + Kalman inputs | .698 | .610 | .773 | .696 |

- **GRU vs the references** at t=10: +0.017 to +0.019 vs n-grams, +0.014 to +0.018 vs
  the HMM model, CI > 0 for every seed at every t ≥ 10.
- **Within issue:** +0.01 at t=10 (n.s.), **+0.03 to +0.05 at t=20 (significant)**. It is
  the first model with a clear *run-level* gain.
- **Giving the GRU the HMM and Kalman beliefs doesn't help** (slightly hurts; the HMM
  input is the culprit).
- The order-free MLP is far behind: order matters.
- The Kalman features add nothing to the HMM inside the LR either.
- Omkar adds a causal CNN and a Transformer. All three nets reach ~0.70 at t=10 and
  0.77–0.79 at t=30; which one doesn't matter much. **Text embeddings of each step's
  command/output made things worse**, probably because the net learns to recognise the
  project instead of the behaviour.
- **Subhrajit's causal 1-D CNN control** (`zoo_cnn`, CV, 3 seeds; `dev_docs/15`): CNN
  .689 vs GRU .701 at t=10, and it loses to the GRU from t=10 on (recurrence matters). A
  CNN that sees only the last 7 steps does worse still (.668): old history matters, the
  same lesson as the HMM's history features. (Omkar's CNN on his branch is a different
  implementation and scores ~.70.)
- **The fold-0 preview overstated the GRU at t=30** (.827 vs .776 over all folds): a
  good "why single-fold numbers aren't claims" example.
- CV only; the val confirmation is pre-declarable but not run.

### 9c. Tuned vs tuned (checklist 8, `configs/experiments/tuned_comparison.yaml`): *pending*

Equal-budget grids (K for the HMM types incl. a K = 24 capacity control for the HSMM; d
for the LDS; C; tree settings). §9a/9b are matched-setting ablations; 9c is the ranking.

### 9e. Final pre-declared comparison (`configs/experiments/final_comparison.yaml`)

**Val** (`results/final_comparison/val`; recorded before test was seen):

| model | pooled@10 | within@10 | pooled@20 | within@20 | pooled@30 | within@30 | succ. lost (stop 10% at t=10) |
|---|---|---|---|---|---|---|---|
| behavior | .681 | .604 | .711 | .641 | .707 | .652 | 3.4% |
| ngram+behavior | .707 | .599 | .722 | .658 | .744 | .686 | 2.8% |
| hmm_hist+behavior_all (3 seeds) | .707 | .601 | .727 | .649 | .766 | .732 | 2.6% |
| landmark trees | .714 | **.634** | .741 | .689 | .761 | .722 | 3.7% |
| **gru** (3 seeds) | **.723** | .621 | **.766** | **.723** | **.792** | **.764** | **2.5%** |
| *oracle* | *.946* | *.500* | *.945* | *.500* | *.951* | *.500* | |

- **Primary claim: not confirmed under the pre-declared rule, narrowly.** GRU − n-grams
  +0.014 to +0.018 (CI lower bounds −0.0004 to −0.003; 0/3 seeds); GRU − HMM model
  +0.013 to +0.018 (2/3 seeds). The effect size matches CV; val's 539 issues give wider
  intervals.
- **Secondary:**
  - GRU − HMM within issue at t=20: **+0.061 to +0.083, CI > 0 in all seeds** (run-level);
  - HMM model − behaviour at t=10: +0.026 (all CI > 0), within issue ≈ 0 (issue-level
    again);
  - HMM vs n-grams: tie;
  - landmark trees − n-grams within issue at t=10: +0.035 [+0.008, +0.060].
- A first val attempt crashed in a val-only code path before computing any metric. It is
  logged in `logs/val_runs.log`; see `docs/EXPERIMENT_LOG.md` #20.

**Test** (`results/final_comparison/test`; run once, logged in `logs/test_access.log`):

| model | pooled@5 | pooled@10 | within@10 | pooled@20 | within@20 | pooled@30 | within@30 | Brier@10 (prior .125) |
|---|---|---|---|---|---|---|---|---|
| behavior | .635 | .709 | .640 | .692 | .654 | .686 | .707 | .118 |
| ngram+behavior | .646 | .716 | .640 | .714 | .676 | .743 | .746 | .115 |
| hmm_hist+behavior_all (3 seeds) | .653 | .722 | .650 | .727 | .708 | .764 | **.800** | .115 |
| landmark trees | .643 | .726 | .661 | .742 | .701 | .771 | .756 | .115 |
| **gru** (3 seeds) | **.662** | **.747** | **.669** | **.771** | **.716** | **.794** | .785 | **.112** |
| *oracle* | *.956* | *.954* | *.500* | *.950* | *.500* | *.951* | *.500* | |

- **Primary claim CONFIRMED on test:**
  - GRU − n-grams +0.028 to +0.033;
  - GRU − HMM model +0.024 to +0.026;
  - the paired CI is above 0 in all 3 seeds for both.
- **Within issue** at t=10, the GRU leads (+0.017 to +0.030), but no difference is
  significant: only **113** test issues have both outcomes among runs still active at
  t=10. At t=20 the GRU beats n-grams within issue in 2/3 seeds.
- **HMM model vs behaviour:** +0.011 to +0.015 at t=10 (CI includes 0 on test, unlike CV
  and val); **+0.032 to +0.040 at t=20 and +0.073 to +0.089 at t=30 (CI > 0)**. Within
  issue at t=30: +0.09 (CI > 0). The HMM's history features help most on long runs,
  and at run level there.
- **HMM vs n-grams:** a tie at t=10; +0.031 at t=30 in one seed.
- **Landmark trees vs n-grams:** +0.010 at t=10 (n.s.), +0.028 at t=20 (CI > 0).
- **Absolute AUROC is higher on test than in CV or val** (behaviour .709 vs .665 CV /
  .681 val), so test issues are somewhat easier to rank. Compare models within the test
  table, not across tables.
- **Stopping the riskiest 10% at t=10:** successes lost 1.3% (behaviour) to 3.0% (HMM),
  compute saved 17.5–19.9%. These are small samples; report them as indicative.

## 10. What the latent-state models explain (`dev_docs/14` §6)

**Important correction (Omkar's exp03, branch `omkar`): pooled trap statistics are
confounded twice.**
1. **Run length.** Trap runs are 2–3× longer, and long runs fail anyway. Adjusting for
   length removes about 2/3 of the old "4–9% success if entered" gap.
2. **Issue difficulty.** Comparing a run with *other attempts at the same issue* (issue
   fixed effects):
   - **broken-edit loop is run-level:** entering it by step 10 → 4–5 points more likely to
     fail than other attempts at the same issue. This holds for K = 6, 8, 10, three
     reference fits, and at step 20;
   - **lost searching is issue-level:** no within-issue effect. Agents get lost mostly on
     issues that beat every attempt;
   - getting to clean edits early is a good sign for the run (−3 to −4 points).

So the pooled class-conditional-HMM contrasts below (estimated across issues) must be
read with this in mind. The **lost-searching escape contrast is probably mostly issue
difficulty**; the **broken-edit** findings are the run-level ones. Omkar's state matching
over 15 fits (5 folds × 3 seeds) finds 5 stable states: exploring, editing, running, lost
searching, broken-edit loop. "Can't run" is not stable. This agrees with exp02b.

**Class-conditional HMM** (shared states, outcome-specific transitions; pooled across
issues, see the correction above):
- Failing runs stay in their traps longer. Lost searching self-loop: fail .96–.98 vs
  success .62–.79 (3 seeds).
- **Successful runs escape lost searching into productive reading 6–12× more often.**
- Productive moves (reading → editing, broken edit → working edit) are 2–3× rarer in
  failing runs.
- *Open:* refit the class-conditional contrast within issue, i.e. only on issues with
  both outcomes, or with issue fixed effects. That would tell whether the escape contrast
  survives.

**Explicit-duration HMM (HSMM):**
- Both traps have a **sharply decreasing hazard of leaving**: lost searching 0.62–0.70
  after 1 step, 0.18–0.20 after 5, 0.05–0.07 after 10.
- The plain HMM forces a constant ~0.02.
- "The longer it's stuck, the more stuck it gets." This explains why time-in-state
  features help.

**Stability across 3 seeds** (exp02b):
- Stable: the two traps and both findings.
- Not stable: 3 of 8 states, and the dwell shape of productive editing.
- So report the traps, not all 8 states.

*Sources:* `results/experiments/exp02/seed{0,1,2}/`, `stability.csv`.

## 11. Engineering lessons (short "process" paragraph)

- **Out-of-memory crashes.** Long batches crashed the 14 GB machine (OOM killer; up to
  18 processes). Fixed with a memory-aware job queue, per-model checkpoints, and parallel
  pre-fitting of HMMs into a cache keyed by (fold issues, settings, seed).
- **The test suite catches real bugs:** the end-to-end runner test found a seed-summary
  bug, and the multi-seed rescoring bug led to a stronger test. 113 tests pass.

## 11a. HSMM capacity control (`configs/experiments/hsmm_capacity.yaml`, CV, seed 0)

Is the explicit-duration HMM (8 states × 3 phases = 24 hidden states) better because it
models durations, or because it is bigger? Paired, alive cohort:

| comparison | t=10 | t=20 | t=30 |
|---|---|---|---|
| plain HMM K=24 − K=8 | +.004 [−.002, +.009] | +.008 [−.003, +.019] | +.003 [−.014, +.018] |
| HSMM − plain HMM K=8 | −.001 [−.004, +.003] | −.003 [−.011, +.005] | +.002 [−.008, +.012] |
| HSMM − plain HMM K=24 | −.004 [−.010, +.002] | **−.011 [−.021, −.001]** | −.001 [−.015, +.015] |

Within issue: all differences n.s.

**Neither durations nor more states improve prediction.** The HSMM's contribution is
interpretive: the decreasing hazard of leaving a trap, which a plain HMM cannot express.
(The 3-seed mean difference at t=30 in the zoo table, +0.009, is not significant;
seed 0's paired difference is +0.002.)

## 11b. K selection (Omkar, branch `omkar`, `configs/experiments/k_selection.yaml`)

- CV over K = 4, 6, 8, 10, 12, 16 (seed 0): **K = 8 is chosen**. Fewer states do worse on
  long runs; more states only add modes that don't reproduce between fits.
- This supersedes "K = 8 because it was the top of the val-likelihood grid"
  (`dev_docs/07`).
- Note: Subhrajit's `parallel_dev` line chose K = 14 by log-likelihood. CV prediction and
  stability are the protocol's criteria, so report K = 8 and mention the
  likelihood-vs-prediction disagreement as a finding: likelihood keeps improving with K
  while AUROC doesn't.
- My `tuned_comparison` run (still going) covers the other families (class-HMM, rich,
  HSMM incl. a K = 24 capacity control, LDS, C, trees).
- **K = 14 re-check** (`dev_docs/16` §4). K = 14 was not in Omkar's grid.
  - **Prediction (`k14_check`, CV, 3 seeds):** K = 14 − K = 8 at t = 10 = −0.001 to
    −0.002 (n.s. in every seed, pooled and within issue); +0.010 at t = 30 (significant
    in 1/3 seeds). It still ties n-grams. K = 8 stays.
  - **Modes (`exp04`, train only):** on main's data, 6 of parallel_dev's 14 named modes
    reappear in all 3 seeds: reading code, first edit, clean edit, run once, broken-edit
    loop (4.8–5.2× failed:solved) and lost searching (17–19×). Stuck searching (22× in
    `hmm_modes.md`) reappears in only 1 of 3 seeds, so don't headline it.
  - The only rare K = 14 mode is the `idle` loop, a symbol parallel_dev's parser lacked.
  - About half the states reproduce across seeds at both K = 8 and K = 14.

## 11c. Independent replication: the `parallel_dev` line (Subhrajit; `archive/parallel_dev`, `dev_docs/16`)

A second pipeline, built in parallel with a different parser (10 symbols), its own splits,
K = 14, balanced LR weights, and val-based evaluation (exploratory, experiments E0–E7),
reached the same conclusions wherever it asked the same question:

| finding | parallel_dev (val) | main (protocol) |
|---|---|---|
| HMM features add to behaviour counts, t = 10 | +0.023 [+0.005, +0.039] | CV +0.014; val +0.021 |
| hidden states ≈ Markov / n-grams | yes (E5, E6) | yes (§7) |
| that gain within issue, t = 10 | −0.006 [−0.026, +0.010] | −0.010 [−0.027, +0.007] |
| within-issue AUROC at t = 10 | .599 | ≈ .59 |
| class-conditional generative models | no gain (separate HMMs) | worse (shared-emission cchmm) |
| traps | broken-edit loop, lost searching + 5 more sticky loops | broken-edit loop, lost searching |
| better likelihood ≠ better prediction | HMM LL −1.03 vs Markov −1.22, same AUROC | §4e, §11a |

Its extra contributions:
- **a second manual parser-validation round** (9 rule fixes, 2.75% of steps; round 2
  clean);
- **14 named modes** (7 normal-work modes and 7 sticky loops, the strongest failed:solved
  ratios being stuck searching 22× and lost searching 14×;
  `archive/parallel_dev/docs/hmm_modes.md`);
- the K = 14 choice by mode distinctness.

The two pipelines differ on 1.0% of steps. The splits share 520/539 val and 515/539 test
issues; 22 of main's test issues were in parallel_dev's train/val, so its models are never
used on main's test.

## 12. Limitations to state

- One agent scaffold (SWE-agent) and one model family (Llama-3). No held-out-model test
  is possible.
- Run-level (within-issue) signal is weak early in a run: about 0.59 at t = 10.
- HMM states beyond the two traps are not reproducible across seeds. EM is fragile.
- §9a/9b comparisons use fixed settings; only §9c is tuned.
- Explanations are not validated against human failure labels (skipped for the course
  submission).
- **The parser version.** All results use the parser on main. Subhrajit's
  `parallel_dev` has a manual-validation round 1 with a few extra rules not on main:
  ANSI colour stripping, `File exists` as an edit error, `markdown`/`pandoc` = test,
  browsers = inspect, a finer `usage:` rule. They are small; round 1 changed 2.75% of
  steps, most of which main already has. The report should describe main's parser.
  Measured on 3,000 runs (`dev_docs/16` §2): the parsers differ on 1.01% of steps (main
  flags more test/inspect errors) plus 0.29% `idle`; the parallel_dev-only rules touch
  ≈ 0.05% of steps.
- The neural nets are the most accurate but explain nothing by themselves; the HMM (the
  broken-edit trap) is the explanation.

## 13. Still to come

- **9b:** latent-state zoo results.
- **9c:** tuned comparison.
- Done: val confirmation (not met, narrowly) and the single test run (primary claim met).
