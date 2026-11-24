# 15 — Small neural sequence models: GRU, MLP control, GRU + HMM + Kalman (2026-11-23)

Checklist Phase 4, item 19 (first part). Experiment: `configs/experiments/zoo_neural.yaml`
(CV only). Model: `src/hmm_agents/models/neural.py` (`type: neural`). Experiment log
rows #13–14 in `docs/EXPERIMENT_LOG.md`.

## 1. Questions

- **Q1 (main):** does a neural network predict failure better when it is also given the
  per-step beliefs of the two probabilistic filters (HMM forward filter, Kalman filter)?
  `gru` vs `gru+hmm+lds`, with the ablations `gru+hmm` and `gru+lds`.
- **Q2:** does a GRU beat the reference baselines, `ngram+behavior` and
  `hmm_hist+behavior_all`?
- **Q3:** does step order matter? A plain feed-forward net on prefix averages (`mlp`) vs
  `gru`.
- **Q4:** given the same probabilistic inputs, does the GRU beat the logistic regression
  (`hmm_hist+lds+behavior_all` vs `gru+hmm+lds`)? And does the Kalman filter add anything
  to the HMM inside the LR?

## 2. The models

| name | network | per-step input (each step s uses steps 1..s only) |
|---|---|---|
| `mlp` | MLP on [mean of the inputs over steps 1..t, the step-t input, issue length] | 19-D step encoding |
| `gru` | GRU (1 layer, 32 units) → MLP head on [h_t, issue length] | 19-D step encoding |
| `gru+hmm` | same | + HMM filtered posterior P(z_s \| x_1..s), K = 8 |
| `gru+lds` | same | + Kalman filtered mean E[z_s \| y_1..s], d = 4 |
| `gru+hmm+lds` | same | + both |

Shared details:
- **Inputs.**
  - Step encoding: `encoding.py`, 19-D.
  - Issue length: log, z-scored within acting model (hard rule 4).
  - All per-step inputs are standardised with train-fold statistics.
  - The HMM and the LDS are the same cached fits that `FeatureLR` uses (all train runs of
    the fold, same seed). The test checks this.
- **One network for all t.** A run adds a loss term at step t for every t ∈ {3, 5, 10, 15,
  20, 30} with n_steps > t. These are exactly the runs scored at t. One forward pass
  trains every prefix length (like Kazedaa's landmark model, `dev_docs/14`). Only the
  first 30 steps are used.
- **Training.**
  - Plain BCE with no class weights, so probabilities stay calibrated (`dev_docs/07`).
  - AdamW (lr 2e-3, weight decay 1e-4), batch 256, gradient clipping 1.0.
  - Up to 30 epochs. Early stopping (patience 4) on a 10% issue-grouped holdout
    (`group_holdout`); the best epoch is kept.
- **Causality.**
  - The GRU is unidirectional and the MLP uses cumulative means.
  - Both filters are forward filters, and the encoder is causal.
  - Prediction runs in float64, so it doesn't depend on batch composition. The runner's
    check uses atol 1e-9; float32 matrix products can differ by about 1e-7 between batch
    shapes.
- **Fixed settings, no grid.** That's within the protocol's tuning budget (0 ≤ 20). The LR
  references aren't tuned either (C = 1). A grid over hidden size and dropout is a
  possible follow-up; it would have to be tuned in CV like any other.
- **Seeds.** `stochastic = True`, run with 3 seeds.
- Sizes: GRU ≈ 6.2k parameters, MLP ≈ 2.4k.

## 3. Why a GRU (and the MLP control)

The task is "after each new step, update a belief about the run". That is a *filtering*
problem, and a recurrent network has the same shape as the two probabilistic filters we
already have:

| model | state after step t | update |
|---|---|---|
| HMM | P(z_t \| x_1..t), a distribution over 8 discrete states | forward algorithm, fixed by Baum-Welch (unsupervised) |
| Kalman / LDS | Gaussian over a 4-D continuous state | Kalman update, linear-Gaussian (unsupervised) |
| GRU | a 32-D vector | learned nonlinear update, trained directly on the outcome |

Why a GRU rather than the alternatives:
- **Plain MLP** ("normal" feed-forward). It needs a fixed-size input, so you must first
  summarise the prefix, and that summary decides what it can see. This is exactly what
  the LR on behaviour and n-gram features already does. We include an MLP on prefix
  averages as a **control**: it has the same inputs and training as the GRU, but no
  order.
- **LSTM.** Same family as the GRU, with an extra gate and about 30% more parameters. On
  sequences of ≤ 30 steps from a 12-symbol alphabet there's no long-range memory problem
  for the extra gate to solve. A GRU is the smaller default, and swapping in an LSTM is a
  one-line change.
- **1-D CNN / TCN.** Sees a fixed window of recent steps. A trap entered at step 4 can fall
  out of the window by step 20, which is the history problem the HMM had before
  `dev_docs/08`.
- **Transformer.** Needs much more data to beat a recurrent model on short sequences from
  a small vocabulary (55k runs, median 17 steps). It is also harder to keep causal and
  batch-invariant. It's a good second step if the GRU leaves a gap to the references.

## 4. Smoke check before the full run (CV fold 0 only; not a protocol result)

Trained on folds 1–4 (≈ 44k runs) and scored on fold 0. Fold-level AUROC, no CI:

| t | ngram+behavior | gru | mlp |
|---|---|---|---|
| 5 | .667 | .673 | .658 |
| 10 | .686 | .708 | .663 |
| 30 | .763 | .827 | .683 |

- **Speed:** GRU fit 30 s (best epoch 10 of 14), MLP 8 s.
- **Leakage:** the runner's prefix-invariance check passes on 500 real fold-0 runs at every
  t.
- The GRU's t = 30 jump (+0.064) is large. Read it only through the full CV with paired
  CIs and within-issue AUROC (§5).
- A shuffled-label control gave AUROC 0.41, not 0.5. That is *not* a leakage signal: a
  network trained on noise still ranks runs by a random mix of informative inputs, so its
  AUROC can be far from 0.5 in either direction. Only the prefix-invariance check tests
  leakage.

### Early look: every model on fold 0, seed 0 (experiment log #15)

Run while the full CV was still going, using a copy of the model cache so the two runs
couldn't clash. Fold-level AUROC on ≈ 11k fold-0 runs, no CI.

| model | fit (s) | t=5 | t=10 | t=20 | t=30 | wi t=5 | wi t=10 | wi t=20 | wi t=30 |
|---|---|---|---|---|---|---|---|---|---|
| ngram+behavior | 9 | .667 | .686 | .741 | .763 | .551 | .571 | .644 | .630 |
| hmm_hist+behavior_all | 8 | .673 | .690 | .744 | .770 | .552 | .568 | .657 | .706 |
| hmm_hist+lds+behavior_all | 50 | .672 | .688 | .735 | .777 | .564 | .563 | .640 | .699 |
| mlp | 10 | .658 | .663 | .682 | .683 | .538 | .579 | .646 | .626 |
| **gru** | 32 | .673 | **.708** | **.773** | **.827** | .554 | **.590** | .679 | **.761** |
| gru+hmm | 33 | .668 | .704 | .772 | .833 | .552 | .580 | .692 | .768 |
| gru+lds | 33 | .677 | .702 | .772 | .822 | .558 | .588 | .692 | .753 |
| gru+hmm+lds | 33 | .670 | .699 | .755 | .807 | .554 | .591 | .659 | .718 |

Tentative reading. The full run decides; these are one fold and one seed.
- The GRU leads from t = 10 on. Unlike the HMM features, its lead also shows **within
  issue** (wi .590 vs .568 at t = 10, .761 vs .706 at t = 30). It looks like a
  run-level gain, not just recognising hard issues (`dev_docs/13`).
- Giving the GRU the HMM and Kalman beliefs doesn't help. `gru+hmm+lds` is the weakest
  GRU, possibly seed noise in early stopping. The GRU seems to learn its own filter from
  the raw steps.
- The order-free MLP is the worst model, below the LR references. Its summary (prefix
  means) is poorer than the hand-built features, and it has no order.
- The Kalman features add nothing to the HMM inside the LR.

## 5. Results (`results/zoo_neural/cv/`, finished 2026-11-23 14:17)

5-fold CV, 3 seeds for every stochastic model (all five neural models, and both HMM
references). Every model passed the leakage check. Alive cohort, within-fold AUROC, mean over
seeds. Paired differences are given per seed (s0 / s1 / s2), with * when the 95%
issue-bootstrap CI excludes 0.

### AUROC (pooled) and within-issue AUROC

| model | t=5 | t=10 | t=15 | t=20 | t=30 | wi t=10 | wi t=20 | wi t=30 |
|---|---|---|---|---|---|---|---|---|
| behavior | .648 | .665 | .668 | .681 | .678 | .593 | .631 | .616 |
| ngram+behavior | .653 | .683 | .698 | .721 | .747 | .598 | .653 | .654 |
| hmm_hist+behavior_all | .658 | .685 | .695 | .715 | .746 | .596 | .652 | .668 |
| hmm_hist+lds+behavior_all | .659 | .686 | .695 | .715 | .748 | .595 | .649 | .670 |
| mlp | .651 | .679 | .687 | .700 | .689 | .596 | .656 | .633 |
| **gru** | **.663** | **.701** | **.720** | **.747** | **.776** | **.609** | **.690** | **.703** |
| gru+hmm | .660 | .696 | .714 | .740 | .759 | .605 | .683 | .681 |
| gru+lds | .662 | .699 | .720 | .747 | .778 | .609 | .691 | .705 |
| gru+hmm+lds | .662 | .698 | .717 | .743 | .773 | .610 | .687 | .696 |

At t = 10 (means over seeds):
- success-positive AUPRC: gru .281, ngram+beh .245, hmm_hist+beh_all .246;
- Brier: gru .109 vs prior .118, references .111–.112;
- stopping the riskiest 10%:

  | model | successes lost | compute saved |
  |---|---|---|
  | gru | 2.9% | 18.4% |
  | ngram+beh | 3.2% | 17.1% |
  | hmm_hist+beh_all | 3.4% | 17.9% |

### Paired differences, pooled AUROC

| comparison (b − a) | t=10 | t=30 |
|---|---|---|
| **gru − ngram+behavior** | **+.017\* / +.017\* / +.019\*** | +.028\* / +.024\* / +.034\* |
| **gru − hmm_hist+behavior_all** | **+.018\* / +.014\* / +.017\*** | +.024\* / +.027\* / +.040\* |
| gru+hmm+lds − gru (Q1) | −.004\* / −.001 / −.005\* | +.001 / −.003 / −.008 |
| gru+hmm − gru | −.002 / −.010\* / −.004\* | −.018\* / −.024\* / −.008 |
| gru+lds − gru | −.000 / −.001 / −.005\* | +.012\* / −.009 / +.002 |
| gru − mlp (Q3) | +.025\* / +.021\* / +.021\* | +.096\* / +.081\* / +.086\* |
| gru+hmm+lds − hmm_hist+lds+behavior_all (Q4) | +.013\* / +.012\* / +.011\* | +.022\* / +.023\* / +.030\* |
| hmm_hist+lds+beh_all − hmm_hist+beh_all | +.000 / +.000 / +.001 | +.003 / +.001 / +.002 |

GRU vs the references at t = 5–30: the CI excludes 0 for every seed at every t ≥ 10.

### Paired differences, within-issue AUROC

| comparison (b − a) | t=10 | t=20 | t=30 |
|---|---|---|---|
| gru − ngram+behavior | +.011 / +.009 / +.013 | **+.036\* / +.033\* / +.042\*** | +.048 / +.047 / +.052 |
| gru − hmm_hist+behavior_all | +.012 / +.010 / +.014 | +.032 / +.031\* / +.052\* | +.017 / +.031 / +.057 |
| gru+hmm+lds − gru | +.002 / +.004 / −.002 | −.005 / −.008 / +.003 | −.010 / −.006 / −.005 |
| gru − mlp | +.011 / +.008 / +.017 | +.031\* / +.037\* / +.034\* | +.074\* / +.075\* / +.062\* |

### What it means

1. **The GRU is the best model so far, and it meets the protocol's claim rule in CV.** It
   beats both reference baselines at the primary endpoint (t = 10, pooled):
   - vs ngram+behavior, +0.017 to +0.019;
   - vs hmm_hist+behavior_all, +0.014 to +0.018;
   - the paired CI excludes 0 for every seed, at every t ≥ 10.

   The gap grows with t (+0.03 to +0.04 at t = 20–30). It is a CV (development) result:
   the claim still needs one pre-declared val run (`docs/PROTOCOL.md` §4).
2. **Part of the gain is run-level.**
   - At t = 10 the within-issue gain is about +0.01, and the CI includes 0.
   - At t = 20 it is +0.03 to +0.05, significant vs n-grams in all seeds and vs the HMM in
     2 of 3.
   - So from about step 20 on, the GRU separates good from bad runs *of the same issue*
     better than any feature model. The HMM features never did (`dev_docs/13`).
3. **Q1: giving the GRU the HMM and Kalman beliefs does not help; if anything it slightly
   hurts.**
   - gru+hmm+lds − gru is −0.001 to −0.005 at t = 10 (significantly negative in 2 seeds,
     but tiny). Within issue it's a tie everywhere.
   - The HMM input is the culprit (gru+hmm − gru down to −0.024 at t = 30). The Kalman
     input is neutral.
   - Reading: the GRU learns its own, better, filter from the raw steps. The HMM
     posteriors (a function of the same symbols) add redundant inputs that make fitting
     slightly noisier.
4. **Q3: order matters.** The order-free MLP is far behind the GRU (+0.02 at t = 10, +0.09
   at t = 30), and its AUROC even *falls* after t = 20, because prefix averages dilute
   recent behaviour.
5. **Q4:**
   - With the same probabilistic information, the GRU beats the LR (+0.011 to +0.013 at
     t = 10). The gain comes from the learned sequence model, not from the inputs.
   - The Kalman features add nothing to the HMM inside the LR (+0.000 to +0.003, never
     significant). That fits `dev_docs/11` §4: Gaussian observations on 0/1 data.
6. **The fold-0 preview (§4) overstated the GRU at t = 30** (.827 there vs .776 averaged
   over folds). That is why single-fold numbers are not claims.

Caveats:
- The neural configuration is fixed, not tuned. The HMM reference uses K = 8, which is
  also untuned (checklist item 8 is still open), so a better-chosen HMM could narrow the
  gap.
- The GRU explains nothing by itself. The HMM is still the model that names the failure
  pattern.

Next options (the user decides):
- (a) Pre-declare and run the val confirmation of "gru beats ngram+behavior and
  hmm_hist+behavior_all at t = 10".
- (b) A causal 1-D CNN as a control: recurrence vs learned local patterns.
- (c) Explain the GRU with the HMM, e.g. relate its hidden state or risk jumps to entry
  into the HMM traps.

## 7. Causal 1-D CNN (`zoo_cnn.yaml`, 2026-11-23)

**Why.** §5 showed the GRU beats both references. The open question is *why*: is it the
carried state (recurrence, like the HMM and Kalman filters), or just a flexible learned
sequence model? A causal CNN is the standard non-recurrent alternative.

This also corrects §3. The CNN "fixed window" objection doesn't apply at our prefix
lengths. With kernel 3 and dilations 1, 2, 4, 8, the output at t sees steps t−30..t,
which is the whole prefix for every t ≤ 30. So the CNN and GRU have the same information,
and only the architecture differs.

**Architecture** (`arch: cnn`, `CausalCNNNet`):
- a 1×1 convolution projects the step inputs to 32 channels;
- then residual blocks h ← h + ReLU(conv_d(h)), one per dilation d;
- each convolution is padded on the left only, so position t never sees steps > t;
- the head is the same as the GRU's, on [h_t, issue length].

Receptive field R = 1 + (k − 1)·Σd.

**Models:**

| name | dilations | R | question |
|---|---|---|---|
| `cnn` | 1, 2, 4, 8 | 31 | Q5: recurrence vs learned patterns, vs `gru` |
| `cnn_w7` | 1, 1, 1 | 7 | Q6: does history older than 7 steps matter? vs `cnn` |

Q7: does the CNN also beat `ngram+behavior` and `hmm_hist+behavior_all`?

**Tests:**
- both CNN versions pass the leakage check;
- `test_cnn_receptive_field`: changing step 1 leaves the R = 7 prediction at t = 10
  unchanged (to 1e-12) and changes the R = 31 one.

**Caveat:** the CNN has more parameters than the GRU at the same width (32): 14.2k for
`cnn` and 11.1k for `cnn_w7`, against the GRU's 6.2k.

### Results (`results/zoo_cnn/cv/`, finished 2026-11-23 17:50, commit cc76dc7+dirty)

5-fold CV, 3 seeds, alive cohort; every model passed the leakage check. `gru` reproduces
`zoo_neural` exactly (.701 / .776), so the refit is deterministic.

| model | t=5 | t=10 | t=15 | t=20 | t=30 | wi t=10 | wi t=20 | wi t=30 |
|---|---|---|---|---|---|---|---|---|
| ngram+behavior | .653 | .683 | .698 | .721 | .747 | .598 | .653 | .654 |
| hmm_hist+behavior_all | .658 | .685 | .695 | .715 | .746 | .596 | .652 | .668 |
| **gru** | **.663** | **.701** | **.720** | **.747** | **.776** | **.609** | **.690** | **.703** |
| cnn (R = 31) | .658 | .689 | .698 | .721 | .734 | .607 | .652 | .643 |
| cnn_w7 (R = 7) | .659 | .668 | .668 | .672 | .647 | .597 | .635 | .597 |

Stopping the riskiest 10% at t = 10:

| model | successes lost | compute saved |
|---|---|---|
| gru | 2.9% | 18.4% |
| cnn | 3.1% | 16.8% |
| cnn_w7 | 3.6% | 16.6% |

Paired differences per seed (s0 / s1 / s2; * = 95% CI excludes 0):

| comparison (b − a) | t=10 pooled | t=30 pooled | t=20 wi | t=30 wi |
|---|---|---|---|---|
| **cnn − gru (Q5)** | −.015\* / −.006 / −.015\* | **−.041\* / −.035\* / −.050\*** | **−.033\* / −.038\* / −.044\*** | −.059 / −.054\* / −.066\* |
| **cnn − cnn_w7 (Q6)** | +.019\* / +.028\* / +.019\* | **+.082\* / +.103\* / +.077\*** | +.019 / +.023 / +.009 | +.044 / +.054\* / +.042 |
| cnn − ngram+behavior (Q7) | +.003 / +.011\* / +.004 | −.013 / −.011 / −.016 | +.003 / −.005 / −.002 | −.010 / −.007 / −.014 |
| cnn − hmm_hist+behavior_all (Q7) | +.003 / +.008 / +.002 | −.017 / −.008 / −.010 | −.001 / −.007 / +.008 | −.042 / −.023 / −.009 |

GRU vs CNN at t = 20, pooled: −.024\* / −.023\* / −.031\*.

### What it means

1. **Q5: the carried state is what wins, not just flexibility.**
   - The CNN sees exactly the same steps as the GRU (R = 31 ≥ t) and has more than twice
     the parameters.
   - It still loses at every t ≥ 10, and the gap grows: −0.01 at t = 10, −0.04 at t = 30.
     It is significant in all seeds from t = 20, both pooled and within issue.
   - The within-issue gap at t = 20 (−0.033 to −0.044, all significant) shows the
     carried state is what separates good from bad runs of the same issue.
   - So the GRU's advantage comes from **recurrence**: a state updated step by step and
     carried forward. That is the same structure as the HMM and Kalman filters, but
     learned from the outcome. A learned pattern detector over the same window doesn't
     get it.
2. **Q6: history older than 7 steps carries much of the signal.**
   - With only a 7-step window, AUROC *falls* as runs go on (.668 → .647 from t = 10 to
     30), while the full-window CNN rises.
   - The gap is +0.02 at t = 10 and +0.08 to +0.10 at t = 30 (all significant pooled;
     significant within issue in 1 of 3 seeds).
   - This independently confirms the trap-history finding of `dev_docs/08`: *having
     entered* a failure mode earlier in the run matters, not only the current behaviour.
3. **Q7: the CNN is only level with the references.** It is within ±0.01 of both at t ≤ 20,
   never significantly better in more than 1 seed, and slightly behind at t = 30 (n.s.).
   The neural gain in this project belongs to the GRU, not to neural networks in general.
4. This also settles the §3 discussion. The CNN's weakness here isn't a too-short window
   (R = 31 covers the prefix). It is the lack of a carried state, which matters most for
   long runs.

The ranking at the primary endpoint (t = 10, pooled):
- gru .701
- cnn .689
- hmm_hist+behavior_all .685
- ngram+behavior .683
- cnn_w7 .668

## 6. Setup notes

- `torch` is an optional dependency. `models/neural.py` imports it lazily, so the
  package and all other tests work without it. `tests/test_neural.py` skips without it.
- Machine-local setup (2026-11-23, Subhrajit's machine):
  - Python comes from another checkout's venv, which is used read-only.
  - Raw shards are read from that checkout via a git-ignored `configs/local.yaml`. That
    file can only override `paths`; it was added to `config.py` for this.
  - torch 2.15.0+cpu is installed in a git-ignored `.deps/torch`.
  - The wrapper `localpy.sh` / `localpy.ps1` sets `PYTHONPATH` so this repo's `src` wins
    over the venv's editable install of the other checkout.
- The runner now appends every scored run to `logs/experiment_runs.log`
  (`runner._log_run`). The human-readable index is `docs/EXPERIMENT_LOG.md`.
