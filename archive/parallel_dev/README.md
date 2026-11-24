# The `parallel_dev` line: exploratory HMM experiments E0–E7 (archived, runnable)

Subhrajit developed this line on the `parallel_dev` branch from 2026-11-21 to 2026-11-23,
in parallel with `main`, to try ideas for improving the HMM. It forked from `main` at
`ca6ba1d` ("Preliminary workspace setup"), before either side's parser work, so the two
lines have separate parsers, feature code and evaluation scripts.

This folder is a **frozen, self-contained snapshot** of that line at commit `9528af0`.
Its code still runs, and its results are included. The branch history itself is kept in
git; it was merged into `main` with `git merge -s ours` (history only, no code).

**Status.** This line is **exploratory**:
- every experiment was scored on val directly;
- there was no cross-validation;
- it was developed before the protocol (`docs/PROTOCOL.md`).

The project's reported results come from `main`'s protocol pipeline. Each experiment
here has a counterpart there (table below). Where both lines asked the same question,
they agree, which makes them **independent replications**: different parser, splits,
K and evaluation code. Integration notes and the measured differences are in
[`dev_docs/16_parallel_dev_integration.md`](../../dev_docs/16_parallel_dev_integration.md).

## Experiments

The full write-up (setup, numbers, conclusions, and why each step came next) is
[`docs/experiment_log.md`](docs/experiment_log.md).

| # | Experiment | Result (val) | Counterpart on `main` | Agreement |
|---|---|---|---|---|
| E0 | Parser validation, rounds 1–2 ([`docs/parser_decisions.md`](docs/parser_decisions.md)) | 9 rule fixes; 2.75% of steps changed symbol | `dev_docs/02` (145/150 steps correct by hand) | 5 of the 9 rules are on `main` too. The other 4 change about 40 of 81,088 steps (`dev_docs/16` §2) |
| E1 | K grid 4–12 | val LL still rising at K = 12 | `dev_docs/05`, `07` | Same: likelihood keeps rewarding more states |
| E2 | K grid 14/16/20 + mode distinctness | K = 14: the largest K with no rare or duplicate modes | Omkar's `k_selection` (CV, K = 8); `k14_check` + `exp04` | **Disagree on K:** distinctness picks 14, CV prediction + stability pick 8. Resolved in `dev_docs/16` §4 |
| E3 | K = 14 refit + interpretation ([`docs/hmm_modes.md`](docs/hmm_modes.md)) | 14 named modes; 7 sticky loops, mostly in failed runs | `dev_docs/05` traps; `exp02`/`exp02b`; Omkar's `exp03` | Broken-edit loop and lost searching found by both |
| E4 | Early prediction v1 | HMM ≈ hand-made counts; HMM + counts slightly best | `dev_docs/05`, `06` | Same |
| E5 | HMM memory features + issue-bootstrap CIs + Markov baseline | HMM + counts − counts = +0.023 [+0.005, +0.039] at t = 10; HMM = Markov | `dev_docs/08` (`hmm_hist` ⊃ these features), `10`, `12` | Same size (main: val +0.021, CV +0.014); HMM ≈ n-gram on both |
| E6 | Class-conditional HMM / Markov (one HMM per outcome) | No gain; HMM still = Markov | `zoo_hmm_family` `cchmm` (shared emissions), `zoo_classifiers` Markov | Same: generative class models do worse than shared states + LR |
| E7 | Within-issue evaluation | The t = 10 gain disappears within issue (−0.006 [−0.026, +0.010]) | `dev_docs/13` (`auroc_wi`, same definition) | Same (main: −0.010 [−0.027, +0.007]) |

## How this line differs from `main`

| | `parallel_dev` (this folder) | `main` |
|---|---|---|
| Symbols | 10 (no `idle`) | 12 |
| Splits | built by its own `02_preprocess.py` (stratified, issue-grouped) | frozen `configs/splits.csv` |
| HMM | K = 14, 5 restarts | K = 8, 10 restarts |
| Classifier | LR with balanced class weights | calibrated LR (`class_weight: null`) |
| Evaluation | val directly, issue-bootstrap CIs | 5-fold CV in train → pre-declared val → test once |

The two split tables are nearly identical: 520 of 539 val issues and 515 of 539 test
issues are the same. However, **22 of `main`'s test issues are in this line's train or
val splits**. Never use the models or predictions in this folder for anything scored on
`main`'s test split.

**The only change to the snapshot:** the `--eval-split test` option of scripts 05, 05b,
06 and 07 is disabled (`choices=["val"]`). This line's test split shares 515 issues with
`main`'s test split, which was used once for the final report run.

## Layout

```
src/hmm_agents/      the package as it was on parallel_dev (10-symbol parser, markov.py, ...)
scripts/             01 download ... 07 within-issue (the E-experiments)
tests/               71 tests (parser round-1 rules, features, within-issue pair counts, HMM)
configs/default.yaml
docs/                experiment_log.md (E0-E7), hmm_modes.md (the 14 modes),
                     parser_decisions.md, parser_validation_round1.md, parser_validation.md (round 2)
results_snapshot/    result tables and figures, copied 2026-11-23 from the working copy
                     (the two prediction parquets, 6.5 MB, are left out; 05 and 06 regenerate them)
models_snapshot/     fitted models: hmm_K{4..20}.npz (E1/E2 grid), hmm_K14_full.npz (= hmm_best,
                     the named model), cc_{hmm,markov}_{failed,solved}.npz (E6), markov.npz (E5)
```

## Running it

The code imports `hmm_agents` from *this* folder, so put it first on `PYTHONPATH`. Do
**not** `pip install` it: that would shadow `main`'s package. Paths in
`configs/default.yaml` are relative to this folder. Its `data/`, `models/` and
`results/` subfolders are git-ignored.

```bash
cd archive/parallel_dev
export PYTHONPATH="$PWD/src"
python -m pytest tests -q                         # 71 tests
# point paths.raw in configs/default.yaml at the downloaded shards (an absolute path works)
python scripts/02_preprocess.py                   # data/processed/runs.parquet (10 symbols)
mkdir -p models results && cp models_snapshot/*.npz models/ && cp -r results_snapshot/* results/
python scripts/03_train_hmm.py --skip-grid        # or reuse the copied models
python scripts/04_interpret.py                    # E3
python scripts/05_early_prediction.py             # E4/E5
python scripts/05b_bootstrap_ci.py                # E5 CIs  (--tag cc for E6)
python scripts/06_class_conditional.py            # E6
python scripts/07_within_issue.py --tag early     # E7      (--tag cc)
```

`03b_compare_k.py` (E2's distinctness check) has been ported to `main` as
`src/hmm_agents/state_match.py`, with tests. `main`'s
`scripts/experiments/exp04_k14_modes.py` uses it to re-check K = 14 and the 14 mode names
on `main`'s data.
