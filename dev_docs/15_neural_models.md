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

## 5. Results (`results/zoo_neural/cv/`)

*(filled in when the run finishes)*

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
