# HMM-based-hidden-state-modelling
Can HMMs model hidden states in AI agents, and predict failure early?

CSE 250A project. We convert SWE-agent trajectories
([nebius/SWE-agent-trajectories](https://huggingface.co/datasets/nebius/SWE-agent-trajectories),
80k runs, CC BY 4.0) into discrete action symbols, fit one unsupervised
categorical HMM with Baum-Welch, interpret its states, and use forward-filtered
state probabilities + behavior features in a logistic regression that predicts
failure from the first *t* steps. See `CSE250A Project Proposal.pdf`.

## Setup

Requires Python ≥ 3.10 (tested on 3.13, Windows).

```bash
python -m venv .venv
# Windows (PowerShell):  .venv\Scripts\Activate.ps1
# macOS/Linux:           source .venv/bin/activate
pip install -r requirements.txt
pip install -e .          # makes `import hmm_agents` work everywhere
pytest                    # 28 tests, a few seconds
```

## Run the pipeline

Every script reads `configs/default.yaml` (override with `--config configs/<yours>.yaml`).

```bash
python scripts/01_download.py              # shards listed in config (default 2 of 12); --all for 1.1 GB
python scripts/02_preprocess.py            # parse -> data/processed/runs.parquet + splits
python scripts/03_train_hmm.py             # Baum-Welch for each K, pick K on validation
python scripts/04_interpret.py             # Viterbi, state occupancy, transition diffs
python scripts/05_early_prediction.py      # prefix features -> logistic regression (val)
python scripts/05b_bootstrap_ci.py          # issue-level bootstrap CIs + paired differences
python scripts/06_class_conditional.py      # class-conditional HMM / Markov (generative classifier)
python scripts/05b_bootstrap_ci.py --tag cc
python scripts/07_within_issue.py           # same-issue pairs only (--tag cc for script 06)
python scripts/05_early_prediction.py --eval-split test   # ONLY for the final report
python scripts/validate_parser.py --n 20   # sheet for the manual parser check
```

On 2 shards the whole pipeline takes about 3 minutes on a laptop.

## Layout

```
configs/default.yaml        all knobs (shards, split fractions, K grid, prefixes)
src/hmm_agents/
  parsing.py                trajectory -> steps -> 10 symbols (action x {ok, err})   <- validate by hand
  data.py                   download shards, build per-run table
  splits.py                 instance-grouped, outcome-stratified splits
  hmm.py                    from-scratch categorical HMM (scaled forward/backward, Baum-Welch,
                            Viterbi, filtering, BIC), batched over padded sequences
  features.py               prefix behavior features, HMM filtered features, per-model z-scoring
  viz.py                    report figures
scripts/                    numbered pipeline steps (see above)
tests/                      brute-force + hmmlearn checks of the HMM, parser and split tests
docs/                       parser validation, HMM modes, experiment_log.md (every experiment)
data/ models/ results/      generated, git-ignored
```

## Splits

All runs of one GitHub issue (`instance_id`) stay in one split. Instances are
stratified by solve rate. `hmm_train` fits the HMM, `clf_train` fits the
classifier, `val` is for every modelling decision, and `test` is used once at
the end.

## Rules that keep the results honest

- Prediction features use **only the first t steps** and the **forward** recursion.
  Viterbi/smoothing are for interpretation (`04_interpret.py`) only.
- At prefix length t we evaluate only runs with more than t steps, so the prefix
  never contains the final step.
- The acting model's name is never a feature; features are z-scored within each model.
- Don't look at `test` until the final run.
