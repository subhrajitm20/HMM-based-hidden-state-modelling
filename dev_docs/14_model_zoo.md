# 14 — Model comparison, part 1: non-deep-learning models (2026-11-20)

Checklist Phase 4, items 15, 15b, 16, 17, 17b, 18, 18b. Course-project plan: compare many
models under one protocol and showcase the findings.

Also closes **7c** (full data budget for the HMM model); see §1.

## 1. 7c result: give the HMM model all the training data

`results/hmm_full_data/cv`, 3 seeds. `hmm_data: all` = HMM and LR both on all train runs;
`split` = HMM on hmm_train, LR on clf_train (the old default).

| t | all − split (mean over seeds) | all − ngram+beh | all − behavior |
|---|---|---|---|
| 3 | +.003 | −.000 | +.007 |
| 5 | +.002 | +.004 | +.010 |
| 10 | **+.005** (CI > 0 in 2/3 seeds) | +.002 | **+.020** |
| 15 | +.007 | −.003 | +.027 |
| 20 | **+.015** | −.006 | +.033 |
| 30 | +.010 (CI > 0 in 1/3 seeds) | −.002 | **+.068** |

- The full budget helps a little and never hurts. The in-sample HMM features (the HMM
  was fitted on the LR's own training runs) cause no visible harm, so **cross-fitting is
  not needed for unsupervised features.**
- At equal data, the HMM ties the n-gram baseline at every t.
- Seeds barely matter: the across-seed spread of every Δ is ≤ 0.007 at t ≤ 15.
- **`hmm_data: all` is the HMM reference from now on** (`hmm_hist+behavior_all`).

**Within issue** (re-scored after `dev_docs/13`): the full budget helps *more* at run level.
`all − split` within-issue = **+0.013 at t=10, CI above 0 in all 3 seeds** (e.g. s0
+0.013 [+0.003, +0.022]); at t=30 +0.033 / +0.014 / −0.009. Against behaviour, the
full-data HMM model is +0.003 within issue at t=10 (CI spans 0) but **+0.069 / +0.053 /
+0.033 at t=30** (CI above 0 in 2/3 seeds). So the HMM's run-level value shows up in
longer prefixes. The same rescoring on val (single fit) gives hmm_hist+beh − behavior =
+0.021 pooled vs −0.009 [−0.044, +0.027] within issue at t=10.

## 2. What was added

All new models are options or feature groups of `FeatureLR`, so features, scaling and
prediction code are shared, and differences come only from the part that changes.

| Item | Model | How | Where |
|---|---|---|---|
| 15 | **Gradient-boosted trees** | `classifier: hgb`: sklearn `HistGradientBoostingClassifier` (200 trees, lr 0.05, 31 leaves, min leaf 50, L2 1.0; no subsampling or early stopping, so deterministic) | `feature_lr.py` |
| 17 | **Landmark model** (discrete-time survival-style) | `landmark: true`: ONE classifier over the stacked (run, t) rows of all prefixes, with log t as an input (LR: also every feature × log t, so effects vary smoothly with t). Replaces 6 per-t models | `feature_lr.py` |
| 15b | **Class-conditional Markov chains** | group `markov`: per-t transition tables for failing and successful prefixes (order 1 or 2, START-padded contexts, Dirichlet α = 1); feature = log-likelihood ratio | `models/generative.py` |
| 16 | **Class-conditional HMM** | group `cchmm`: one set of states with **shared emissions**, class-specific start and transition probabilities; EM initialised from the unsupervised HMM of the same runs (so states = the familiar traps); features = LLR, LLR per step. `transition_contrast()` = log A_fail / A_success | `models/generative.py` |
| 17b | **Rich-alphabet HMM** | `hmm: {alphabet: rich}`: symbol × repeat_cmd × new_file × passed = 96 symbols (`encoding.rich_symbols`); same trap-history features | `encoding.py`, `feature_lr.py` |
| 18 | **Explicit-duration HMM (HSMM)** | `hmm: {n_phases: 3}`: each state expanded into 3 Coxian phases with tied emissions (`hmm.PhaseHMM`); dwell-time distributions are no longer geometric. EM starts at the cached plain HMM (`params_from_hmm`). Features use the macro-state posterior | `hmm.py` |
| 18b | **Linear dynamical system / Kalman filter** | group `lds` (`lds.GaussianLDS`, own EM): d = 4 latent dimensions on the 19-D step encoding; features = last filtered mean, mean of filtered means, log-lik per step | `lds.py` |

**Supervised features are cross-fitted.** `markov` and `cchmm` use labels. If they were
fitted on the LR's own training runs, the LR would see in-sample log-likelihood ratios
(more extreme than held-out ones) and overweight them. So `FeatureLR` gives the LR
**out-of-fold** scores: `crossfit_folds` = 5 folds by issue inside the training runs, then
the scorer is refitted on all of them for prediction (`_crossfit`). The unsupervised
groups (`hmm`, `hmm_hist`, `lds`) don't need this (§1).

**Speed tricks.**
- The LDS shares the data-independent covariance recursions across all sequences, and
  computes smoothed covariances once per distinct length.
- The HSMM starts at the plain HMM, so it needs one EM run, not 10 random restarts.
- Timing on 8,000 real runs, per EM iteration: plain HMM 0.57 s, rich 0.84 s, HSMM
  (K = 8 × 3 phases) 1.43 s, LDS 1.61 s.

**Caching.** New HMM settings (`alphabet`, `n_phases`, `phase_n_init`) are left out of
the cache key at their defaults, so every existing cached HMM stays valid. Checked: the
base HMMs of the new experiments hit the 7c cache for fold 0, seeds 0–2. LDS fits are
cached as `models/cache/lds_<hash>.pkl`.

## 3. Checks (nothing solid broken)

- `hmm.py` refactor (`_m_step`, optional `init_params`): an HMM fitted with the old and
  new code is identical (max |diff| = 0.0).
- `PhaseHMM` with 1 phase = `CategoricalHMM` (same transitions to 1e-8). With 3 phases,
  structural zeros and tied emissions survive EM, and dwell pmfs sum to 1.
- LDS: EM is monotone; the filter's log-likelihood equals the exact joint-Gaussian
  density (to 1e-6); filtering is causal (`tests/test_lds.py`).
- Markov context counts checked by hand; a separable toy problem gives LLR > 0 for every
  failure.
- Every new variant passes the runner's leakage check (future, order and batch
  invariance) in tests.
- 113 tests pass; pyflakes is clean.

**Runner fixes found while running these (long) experiments:**
- **CV checkpoints.** The runner held all predictions in memory until every model had
  finished. The machine stopping (twice) lost hours of fits. Now every finished
  (model, seed) CV result is saved to `results/<exp>/cv/checkpoints/` and reused on
  restart, if the spec, seed, prefixes, data hashes **and the package source code** are
  unchanged (any code edit invalidates them). Checkpoints are deleted once
  `predictions.parquet` is written. Test: `test_cv_checkpoints_resume`.
- `--rescore` of a multi-seed experiment wrote an empty `paired.csv`: the declared pairs
  name `model`, but the saved methods are `model@s<seed>`. Fixed (`pairs_from_methods`),
  and the end-to-end test now checks that pairs survive rescoring.
- `--rescore` of a run interrupted before `config.yaml` was written now works (provenance
  marked unknown).
- **The "machine stopped" events were out-of-memory crashes** (kernel log: OOM killer,
  a 1.9 GB Python process killed, 2026-11-22 20:44). Each process holds ~0.8 GB of runs
  table plus working memory; up to 18 were running on a 14 GB machine. Fixes:
  `scripts/run_queue.py` (memory-aware job queue: start a job only when fewer than N run
  and MemAvailable ≥ a threshold), and `scripts/prefit_cache.py` loads only the columns its
  fits need (0.24 GB instead of 0.81 GB for plain HMMs).
- Long runs: start them detached (`setsid nohup … &`) with `python -u` and a log file.
  CV-fold HMM/LDS fits can be pre-filled in parallel into `models/cache/`, since the cache
  key depends only on the fold's issues, settings and seed
  (`results/zoo_hmm_family/prefit/prefit.py`).

## 4. Experiments

- `configs/experiments/zoo_classifiers.yaml`: behavior, ngram+behavior,
  hmm_hist+behavior_all (references); hgb on ngram+behavior and on everything; landmark
  LR and landmark hgb; markov1, markov2, markov1+behavior.
- `configs/experiments/zoo_hmm_family.yaml`: sequence models alone (ngram, hmm_hist,
  cchmm, lds) and with behaviour (hmm_hist, cchmm, rich, hsmm, lds).

Both run in CV with 3 seeds for stochastic models. Results: §5.

## 5. Results

### 5a. Classifiers and simple sequence models (`results/zoo_classifiers/cv`)

Alive cohort, CV, seed-averaged (3 seeds for HMM-based models; range across seeds
≤ 0.007). "within" = within-issue AUROC. The last two columns: stop the riskiest 10% at
t = 10.

| model | pooled@5 | within@5 | pooled@10 | within@10 | pooled@20 | within@20 | pooled@30 | within@30 | succ. lost | compute saved |
|---|---|---|---|---|---|---|---|---|---|---|
| behavior | .648 | .555 | .665 | .593 | .681 | .631 | .678 | .616 | 3.6% | 15.6% |
| ngram+behavior | .653 | .553 | .683 | .598 | .721 | .653 | .747 | .654 | 3.2% | 17.1% |
| hmm_hist+behavior_all | **.658** | .559 | .685 | .596 | .715 | .652 | .746 | .668 | 3.4% | **17.9%** |
| hgb_ngram+behavior | .625 | .556 | .670 | .600 | .723 | .657 | .775 | **.697** | 3.2% | 16.7% |
| hgb_hmm_hist+ngram+behavior | .627 | .557 | .678 | .601 | .732 | **.664** | **.777** | **.697** | 3.1% | 17.1% |
| landmark_ngram+behavior | .654 | .557 | .684 | .599 | .718 | .647 | .729 | .653 | 3.1% | 17.2% |
| **landmark_hgb_ngram+behavior** | .636 | **.566** | .685 | **.610** | **.733** | .660 | .775 | .678 | **2.7%** | 17.5% |
| markov1 | .639 | .550 | .650 | .568 | .666 | .565 | .685 | .567 | 3.8% | 17.4% |
| markov2 | .635 | .553 | .660 | .579 | .677 | .584 | .689 | .568 | 4.2% | 16.8% |
| markov1+behavior | .651 | .556 | .677 | .594 | .701 | .626 | .715 | .630 | 3.9% | 15.5% |
| *oracle:issue_difficulty* | *.951* | *.500* | *.945* | *.500* | *.944* | *.500* | *.950* | *.500* | | |

Pre-declared paired differences (b − a, alive; pooled and within-issue, 95% CI):

| a → b | t | pooled Δ | within-issue Δ |
|---|---|---|---|
| ngram+beh → hgb_ngram+beh | 10 | **−.014 [−.027, −.001]** | +.002 [−.016, +.021] |
| | 30 | **+.028 [+.009, +.046]** | +.043 [−.003, +.091] |
| hmm_hist+beh_all → hgb on everything (s0) | 10 | −.007 [−.020, +.007] | +.007 [−.013, +.024] |
| | 30 | **+.026 [+.010, +.042]** | +.010 [−.052, +.069] |
| ngram+beh → landmark (LR) | 10 | +.000 [−.003, +.004] | +.002 [−.005, +.009] |
| | 30 | **−.018 [−.029, −.007]** | −.001 [−.033, +.031] |
| hgb per-t → landmark hgb | 10 | **+.016 [+.006, +.025]** | +.010 [−.005, +.026] |
| | 30 | −.000 [−.013, +.011] | −.018 [−.054, +.015] |
| markov1 → markov2 | 10 | **+.011 [+.003, +.018]** | +.011 [−.004, +.026] |
| behavior → markov1+beh | 10 | **+.012 [+.005, +.018]** | +.001 [−.011, +.012] |
| ngram+beh → markov1+beh | 30 | **−.032 [−.047, −.018]** | −.024 [−.075, +.020] |

Reading:
- **Trees help on long prefixes, hurt on short ones.** Per-t boosted trees lose about
  0.014–0.03 at t ≤ 10 (plausibly overfitting noise when there is little history; not
  tested) and gain about +0.03 pooled at t = 30, with the largest
  within-issue AUROC there (0.697). Nonlinearity matters once there is history to
  combine.
- **The landmark form fixes trees' early-t weakness.** One tree model over all t borrows
  strength across prefix lengths: +0.016 over per-t trees at t = 10, and the same at
  t = 30. It has the best within-issue AUROC at t = 5 and 10 (0.566, **0.610**) and loses
  the fewest successes when stopping 10% at t = 10 (2.7% vs 3.2–3.6%). Best overall model
  of this group, **but only significantly so on long prefixes**. Exploratory
  (not pre-declared) pairs, `results/zoo_classifiers/cv/extra_pairs.csv`:
  vs ngram+behavior: t=5 −.018 [−.032, −.004], t=10 +.002 [−.010, +.014] (within +.012
  [−.008, +.034]), t=30 **+.027 [+.007, +.048]**; vs hmm_hist+behavior_all (3 seeds):
  t=5 −.022/−.023/−.022 (all CI < 0), t=10 ≈ 0, t=20 +.017 to +.020 and t=30 +.023 to
  +.034 (all CI > 0). Within-issue differences are never significant. So the edge at
  t = 10 is within noise, and on very short prefixes (t = 5) trees still lose.
- **The linear landmark model doesn't help**: equal to per-t at t ≤ 20, worse at t = 30
  (one smooth coefficient path is too rigid).
- **Class-conditional Markov chains are weaker than bigram counts + LR**, especially on
  long prefixes, and their within-issue AUROC is flat at ~0.57 from t = 10 to 30. A
  likelihood ratio compresses the sequence into one number. That is the control for the
  class-conditional HMM (§5b).
- No model reaches 0.62 within issue at t = 10. Pooled differences between models are
  mostly larger than within-issue ones, and within-issue CIs are wide (only ~540 issues
  with both outcomes at t = 10, fewer later).

### 5b. Latent-state models (`results/zoo_hmm_family/cv`)

*(filled in when the run finishes)*

## 6. What the latent-state models explain (exp02)

`scripts/experiments/exp02_model_explanations.py`: fitted on all train runs (seed 0),
outputs in `results/experiments/exp02/`. State names from the top emissions of the
plain HMM (S-numbers are specific to this fit):

| state | top emissions | reading |
|---|---|---|
| S2 | inspect+err .84 | **lost searching** (failed searches) |
| S5 | edit+err .97 | **broken-edit loop** |
| S1 | test+err .56, idle .31 | **can't run / idle** |
| S0 | test+ok .26, other+err .18, test+err .18 | mixed test/other churn |
| S6 | inspect+ok .85 | productive reading |
| S4 | edit+ok .95 | productive editing |
| S3, S7 | inspect/edit-err; test/submit | transitions, wrap-up |

**Class-conditional HMM: how failing runs move between the same states.** Selected moves
(probability in failing vs successful runs):

| move | fail | success | ratio |
|---|---|---|---|
| S2 → S2 (stay lost searching) | .976 | .751 | ×1.30 |
| **S2 → S6 (escape: failed search → productive reading)** | **.020** | **.243** | **×0.08** |
| S6 → S4 (reading → editing) | .067 | .173 | ×0.39 |
| S5 → S4 (broken edit → working edit) | .040 | .093 | ×0.43 |
| S0 → S4 / S0 → S6 (leave churn) | .008 / .012 | .036 / .047 | ×0.23 / ×0.26 |
| S7 → S3 (after a test, back to broken editing) | .186 | .120 | ×1.55 |

The clearest single explanation: **successful runs escape failed searching 12× more
often**. Failing runs stay in their traps (self-loops of S2, S5, S0 all higher) and
rarely make the "progress" moves (reading → editing, broken edit → working edit).

**Explicit-duration HMM: how long the traps last.** The plain HMM forces a constant
hazard of leaving each state. The HSMM's hazard of leaving after d steps:

| state | plain HMM hazard (constant) | HSMM hazard d=1 | d=5 | d=10 |
|---|---|---|---|---|
| S2 lost searching | .021 | .697 | .200 | .061 |
| S5 broken-edit loop | .051 | .317 | .136 | .029 |
| S1 can't run / idle | .007 | .336 | .089 | .006 |
| S0 churn | .030 | .270 | .190 | .063 |
| S4 productive editing | .710 | .754 | .225 | .019 |

**Every trap has a sharply decreasing hazard**: most visits end within a step or two,
but once a run has been in a trap for 5–10 steps it almost never leaves (hazard 0.6% to
6% per step). The plain HMM can't express this: it averages short and long visits into
one constant (e.g. 2.1% for S2, implying a mean visit of 44 steps, while the HSMM says
most visits last 1–2 steps and a minority become near-permanent). "The longer it's
stuck, the more stuck it gets" is a concrete, checkable explanation, and it explains why
time-in-state features (`cur_dwell`, `max`) help.

### 6b. Stability across seeds (exp02b, checklist 12)

`scripts/experiments/exp02b_stability.py`. exp02 was rerun with seeds 1 and 2
(`results/experiments/exp02/seed{0,1,2}/`). States are matched to seed 0 by the Hellinger
distance between full emission rows (Hungarian assignment); `stability.csv` has every
number.

| state (seed 0) | match (Hellinger, seeds 1 / 2) | self-loop fail vs success (s0; s1; s2) | strongest escape, fail/success | HSMM hazard d=1 / 5 / 10 (s0; s1; s2) |
|---|---|---|---|---|
| **lost searching** | .065 / .104 | .976/.751; .963/.787; .962/.618 | → productive reading: ×0.08; ×0.16; ×0.10 | .70/.20/.06; .63/.19/.05; .62/.18/.07 |
| **broken-edit loop** | .153 / .124 | .957/.901; .823/.648; .814/.650 | varies | .32/.14/.03; .63/.12/.04; .60/.12/.04 |
| productive reading | .068 / .073 | .869/.744; .842/.739; .845/.728 | → editing: ×0.39–0.50 | .22/.32/.13; .32/.30/.14; .29/.27/.16 |
| productive editing | .108 / .047 | .29/.30; .24/.28; .25/.29 | none (≈ 1) | .75/.23/.02; .75/.84/.84; .73/.77/.77 |
| 3 other states (churn, test/idle, inspect/edit-err mix) | .36–.78 | **not reproduced** | | |

**Stable across all three seeds:**
- the two named traps exist (lost searching, broken-edit loop);
- failing runs stay in them longer;
- successful runs escape lost searching to productive reading 6–12× more often;
- both traps have a sharply decreasing hazard of leaving, against a near-constant
  2–18% for the plain HMM.

**Not stable:**
- 3 of the 8 states (EM finds different solutions there, as `dev_docs/07` already showed);
- the dwell-time shape of productive editing;
- which state broken-edit runs escape to.

So the report should present the two traps and their duration effect, not all 8 states.
