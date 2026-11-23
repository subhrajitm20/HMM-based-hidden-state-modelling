# HMM-based hidden state modelling of AI coding agents

CSE 250A course project.

AI coding agents try to fix GitHub issues by running commands one after another: look at
files, edit code, run it, look again, and finally submit. Most runs fail, and many failed
runs keep going for a long time before they give up. We wanted to know two things:

1. Can we tell that a run is going to fail just from its first few steps?
2. Can we say *why*, by pointing to a behaviour pattern such as "keeps making edits that
   get rejected"?

We use a Hidden Markov Model (HMM) for this. The idea is that the agent is always in some
hidden "mode" (exploring, editing, stuck in a loop, ...) and we only see its actions.

## Data

We use [nebius/SWE-agent-trajectories](https://huggingface.co/datasets/nebius/SWE-agent-trajectories)
(CC BY 4.0):
- 79,929 runs of SWE-agent on 3,591 GitHub issues, about 22 runs per issue;
- only 16.8% of runs succeed, and about 77% of issues are never solved by any run;
- 93% of runs come from Llama-3 70B, the rest from 8B and 405B.

The runs are split by issue, so all runs of one issue are in the same split. Each split
has the same success rate. The split is saved in `configs/splits.csv` so it never
changes:

| split | issues | runs | success rate |
|---|---|---|---|
| train (`hmm_train` + `clf_train`) | 2,513 | 55,259 | 16.9% |
| val | 539 | 12,094 | 16.3% |
| test | 539 | 12,576 | 16.6% |

## How it works

1. **Parse.** Every step becomes one of 12 symbols: an action (`inspect`, `edit`,
   `test`, `submit`, `idle`, `other`) plus whether it failed (`ok` / `err`). The parser
   is rule-based and has unit tests for every rule. A hand check of 150 steps found 145
   correct.
2. **Fit an HMM.** A categorical HMM is trained with Baum-Welch (EM) on the symbol
   sequences, without telling it which runs succeeded. We wrote it from scratch in NumPy
   and tested it against brute force and `hmmlearn`.
3. **Name the states.** Each hidden state is named from the symbols it emits and how
   long it lasts.
4. **Predict.** After t steps (t = 3, 5, 10, 15, 20, 30), the forward algorithm gives the
   probability of each state using only the steps seen so far. We summarise that
   history (time spent in each state, whether the run got stuck in one, ...) and feed it,
   along with simple behaviour counts, to a logistic regression that predicts failure.

## Experiments and results

All model choices were made with 5-fold cross-validation on the training issues. The
validation set was used only for one claim we wrote down in advance, and the test set
hasn't been touched yet. Scores are AUROC with 95% confidence intervals from resampling
whole issues. The main comparison point is t = 10.

**The HMM finds a few repeatable behaviour modes.** With 8 states, it splits behaviour
into normal working modes (exploring, editing, running code) and modes where the agent
gets stuck. We refit the HMM 15 times (5 data folds × 3 seeds) and matched states between
fits. Five states came back every time: exploring, editing, running, *lost searching*
(searching for things that aren't there) and the *broken-edit loop* (every edit gets
rejected by the linter). Other "stuck" states we had named before, like "can't run",
changed from fit to fit, so we no longer count them as findings.

**Early prediction works, but only moderately.** AUROC, from cross-validation:

| features | t=10 | t=30 |
|---|---|---|
| issue length only | 0.52 | about 0.5 |
| behaviour counts | 0.665 | 0.678 |
| behaviour + HMM history | 0.685 | 0.746 |
| behaviour + symbol pair counts (n-grams) | 0.683 | 0.747 |
| gradient-boosted trees on everything | 0.678 | 0.778 |
| small neural nets (CNN / GRU / Transformer) on the same step data | 0.70 | 0.77–0.79 |

- **History matters.** The HMM features first added nothing when they only said which
  state the agent is in *now*. Adding the run's history of states fixed that: +0.014
  AUROC over behaviour features in CV and +0.021 on val at t = 10, with both intervals
  above zero.
- **The HMM ties with simple pair counts.** With the same training data, the HMM's 26
  features predict as well as 156 symbol-pair counts. The HMM is only clearly better when
  both get nothing but the symbols, and only on long runs (+0.02 to +0.03 at t = 30).
- **Hand-built features stall at about 0.68 at step 10.** Trees, a single model across all
  steps, class-conditional Markov chains and HMMs, an HMM with a bigger alphabet, an HSMM
  (explicit time-in-state) and a Kalman filter all landed within 0.01 of each other or did
  worse. Trees only help on long runs.
- **Neural nets do get past it.** A small causal CNN, a GRU and a Transformer, given exactly
  the same per-step information, reach about 0.70 at step 10 (+0.015 over the HMM model,
  interval above zero in all 3 seeds) and 0.77–0.79 at step 30 (+0.04). Which network
  doesn't matter much. Adding a text embedding of each step's command and output made
  things *worse*, most likely because the network starts recognising the project instead
  of the behaviour. So the HMM is not the most accurate predictor; its value is that its
  states have names and one of them is a real failure mode (below).
- **K = 8 is the right number of states.** Fewer states do worse on long runs, and more
  states only add modes that don't come back between fits.

**Most of the early signal is about the issue, not the run.** About 77% of issues are
never solved by any run, so a model can score well just by spotting hard issues. If we
only compare runs of the *same* issue, every model drops to about 0.59–0.61 at t = 10,
rising to about 0.70 by t = 30. Another study on the same dataset reports the same
number. The neural nets don't do clearly better here at step 10 (+0.01, not significant),
but by step 20 the Transformer finds noticeably more (0.70 vs 0.65 for the HMM model).

**One trap really is about the run, the other is about the issue.** This is our main new
result.
- The old "runs in a trap succeed only 4–9% of the time" numbers were mostly a run-length
  effect. Trap runs are 2–3 times longer, and long runs fail anyway. Correcting for
  length removes about two-thirds of the gap.
- **Broken-edit loop:** a run that falls into it by step 10 fails about 4–5 percentage
  points more often than *other attempts at the same issue*. This held in every check:
  three reference fits, K = 6, 8 and 10, and still at step 20. That is a real sign that
  this particular run is going wrong.
- **Lost searching** looks just as bad when you pool everything, but within an issue it
  has no effect. Agents get lost mostly on issues that beat every attempt.
- Getting to clean edits early is a good sign for the run (−3 to −4 points).
- The longer an agent sits in a trap, the less likely it is to leave. The chance of
  escaping the broken-edit loop drops from about 32% after one step to 3% after ten.

**Stopping early.** Stopping the riskiest 10% of runs at step 10 saves about 17–18% of the
remaining compute, at the cost of 2–4% of the runs that would have succeeded.

**Still to do:**
- confirm the broken-edit-loop result once on the validation set (written down in
  advance), then run the final test set;
- check the state names against hand-labelled runs;
- the real proof would be an intervention: re-run the agent, step in when it hits the
  loop, and see whether more runs succeed.

## Setup

Python 3.10 or newer (we use 3.14).

```bash
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\Activate.ps1
pip install -r requirements.txt
pip install -e .
pytest                             # 112 tests, about 10 s
```

## Running it

Every script reads `configs/default.yaml` (use `--config` to pass another one).

```bash
python scripts/01_download.py          # download the 12 shards (~1.1 GB)
python scripts/02_preprocess.py        # parse everything into data/processed/runs.parquet (~2 min)
python scripts/03_train_hmm.py         # fit HMMs for several K
python scripts/04_interpret.py         # Viterbi paths, time in each state, transition differences
python scripts/05_embed_steps.py       # text embeddings of each step, only for the *_text neural models (~40 min)

# experiments: cross-validation first, val only to confirm a claim written in the file
python scripts/run_experiment.py configs/experiments/zoo_classifiers.yaml --mode cv
python scripts/compare.py results/<exp>/cv:<method A> results/<exp>/cv:<method B>
python scripts/summarize.py results/zoo_classifiers/cv results/zoo_hmm_family/cv
python scripts/experiments/exp03_trap_validity.py

# only once, for the final report (logged in logs/test_access.log)
python scripts/run_experiment.py configs/experiments/<final>.yaml --mode test --final
```

`scripts/make_splits.py` and `scripts/00b_make_folds.py` were run once to create the
saved splits and folds. They refuse to overwrite them.

## Layout

```
configs/                 settings, saved splits and CV folds, experiment files
src/hmm_agents/
  parsing.py             trajectory -> steps -> 12 symbols
  data.py                download shards, build the runs table
  splits.py              issue-grouped splits and folds
  hmm.py                 categorical HMM (Baum-Welch, filtering, smoothing, Viterbi, BIC)
                         and an explicit-duration version (PhaseHMM)
  lds.py                 linear dynamical system (Kalman filter, RTS smoother, EM)
  features.py            behaviour, HMM and n-gram features for a prefix
  encoding.py            per-step numeric encoding for sequence models
  models/                the model interface and all models we compare
                         (neural.py: causal CNN, GRU and Transformer)
  runner.py              trains and scores models the same way every time
  evaluate.py            metrics, bootstrap intervals, paired comparisons, stopping trade-off
  viz.py                 plots
scripts/                 pipeline steps, experiment runner, comparison tools
scripts/experiments/     one-off experiments
tests/                   unit tests (HMM, parser, splits, evaluation, runner)
data/ models/ results/   generated, not in git
```

## Rules we stick to

- Predictions at step t only use steps 1 to t, and only the forward pass of the HMM.
  Viterbi and smoothing look at later steps, so we use them only to interpret states.
- At step t we only score runs that are still going, so the final step is never seen.
- The name of the acting model is never a feature. Features are standardised within each
  acting model instead.
- The `exit_status` field gives away the outcome, so it is never used as a feature.
- The test set is used once, at the end.
