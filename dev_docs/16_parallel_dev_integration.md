# 16. Integrating the `parallel_dev` line; re-checking K = 14

*2026-11-23. Subhrajit (+ Claude).*

## 1. What `parallel_dev` is, and how it was integrated

Subhrajit's `parallel_dev` branch (2026-11-21 to 23) explored ways to improve the HMM:
- a second round of parser validation;
- choosing K by mode distinctness, which gave K = 14;
- 14 named modes;
- memory features;
- a Markov baseline;
- class-conditional HMMs;
- within-issue evaluation.

It is written up as experiments E0–E7 in
[`archive/parallel_dev/docs/experiment_log.md`](../archive/parallel_dev/docs/experiment_log.md).

It forked from `main` at `ca6ba1d`, before either side's parser revamp. Both lines then
rewrote `parsing.py`, `features.py`, `evaluate.py`, the config and scripts 03/05
independently. A code merge would conflict in about 10 files and bring back scripts that
`main` retired: scripts that score val directly and duplicate the protocol runner.

**Integration:**
- **`archive/parallel_dev/`** holds a frozen, self-contained snapshot of the branch at
  `9528af0`: package, scripts, tests, docs, result tables, figures and fitted models.
  - It runs: its 71 tests pass with `PYTHONPATH=archive/parallel_dev/src`.
  - One safety change: `--eval-split test` is disabled.
  - Its [README](../archive/parallel_dev/README.md) maps every E-experiment to its
    counterpart on `main`.
- **Ported to `main`:**
  - E2's distinctness check (`03b_compare_k.py`), as `src/hmm_agents/state_match.py` with
    tests (`tests/test_state_match.py`), extended with matching states across fits;
  - a protocol re-check of K = 14 and the 14 mode names (§4).
- **History:** `git merge -s ours parallel_dev` records the branch as merged, keeping its
  commits reachable without taking its tree.
- **Not ported**, because `main` already has a protocol version that answers the same
  question (§3):
  - E5's memory features (a subset of `hmm_hist`) and Markov features (`ngram`, class
    Markov);
  - E6's separate-class HMMs (`cchmm` with shared emissions);
  - E7's within-issue AUROC (`auroc_wi`, the same definition: same-issue pairs pooled
    over issues, ties counted as half).

## 2. Measured differences between the lines

**Parser.** Both parsers were run on the same 3,000 runs of shard 0 (81,088 steps; same
step segmentation):

| difference | steps | share |
|---|---|---|
| main labels the step `idle` (parallel_dev: `other`) | 237 | 0.29% |
| any other action or error difference | 820 | 1.01% |
| · `test` step is an error on main, ok on parallel_dev (pytest error counts, `No module named`) | 487 | |
| · `inspect` → `other` on parallel_dev | 121 | |
| · `inspect` step is an error on main only | 111 | |
| · error on parallel_dev only (its `File exists`, `usage:`, ANSI-stripped `ERROR` rules) | 17 | |
| · smaller action differences (browsers, markdown/pandoc, …) and 5 `other` errors on main only | 84 | |

So `main`'s parser flags more errors. parallel_dev's four rules that `main` lacks change
only about 40 steps (0.05%):
- ANSI colour stripping;
- `File exists` as an edit error;
- markdown/pandoc as `test`, browsers as `inspect`;
- the `--help` exemption for `usage:`.

**Decision: keep `main`'s parser.** Every protocol result, including the single test run
(`final_comparison`), uses it. Porting four rules worth 0.05% of steps would invalidate
all of them. The rules stay documented in
`archive/parallel_dev/docs/parser_decisions.md`.

**Splits.** Cross-tabulation of issues (rows: parallel_dev; columns: `main`'s frozen
`configs/splits.csv`):

| | clf_train | hmm_train | test | val |
|---|---|---|---|---|
| clf_train | 1,227 | 13 | 12 | 5 |
| hmm_train | 15 | 1,231 | 5 | 7 |
| test | 8 | 8 | **515** | 7 |
| val | 6 | 5 | 7 | **520** |

The splits are nearly the same: same stratified, issue-grouped construction, built before
`main` froze its table. But **22 of `main`'s 539 test issues** are in parallel_dev's
train (17) or val (5). parallel_dev's fitted models and its val-based choices (K = 14)
must therefore not be carried into anything scored on `main`'s test. The re-check in §4
refits everything on `main`'s train splits.

**Other settings:**

| | parallel_dev | main |
|---|---|---|
| symbols | 10 | 12 (`idle`) |
| K | 14 (5 restarts) | 8 (10 restarts) |
| classifier | LR with balanced class weights | calibrated LR |
| evaluation | val directly, issue-bootstrap CIs | CV in train → pre-declared val → test once |

## 3. Independent replication

Where both lines asked the same question, they agree, despite different parser, splits,
K, classifier weights and evaluation code. This is useful for the report.

| finding | parallel_dev (val; 10 symbols; K = 14) | main (protocol; 12 symbols; K = 8) |
|---|---|---|
| HMM features add to behaviour counts, pooled, t = 10 | +0.023 [+0.005, +0.039] (E5) | CV +0.014 [+0.001, +0.027]; val +0.021 [+0.006, +0.036] (`dev_docs/10`) |
| hidden states ≈ plain Markov / n-gram features | E5, E6 | `dev_docs/10`, `12` |
| that gain disappears within issue, t = 10 | −0.006 [−0.026, +0.010] (E7) | −0.010 [−0.027, +0.007] (`dev_docs/13`) |
| within-issue AUROC of the counts at t = 10 | .599 | ≈ .59 for every model |
| run-level signal grows with t | .60 → .66 (t = 10 → 20) | .59 → .65–.70 (t = 10 → 30) |
| class-conditional generative models don't beat discriminative LR | separate HMMs, E6 | shared-emission `cchmm`, `zoo_hmm_family` |
| failure traps | broken-edit loop, lost searching (+ 5 more sticky loops) | broken-edit loop, lost searching (stable across seeds and fits; exp02b, Omkar's exp03) |
| better likelihood ≠ better prediction | E1/E2, E6 (HMM LL −1.03 vs Markov −1.22, same AUROC) | `dev_docs/07` (10 restarts), §11a (K = 24) |

**Where they disagree: K.**
- parallel_dev picked K = 14 as the largest K whose modes are all used and distinct
  (val LL still rising).
- Omkar's CV `k_selection` (K = 4–12, 16; one seed) picked K = 8 by prediction plus
  stability across fits.
- These are different criteria, so both can be right: §4 tests K = 14 on `main`'s
  criteria.

## 4. Re-checking K = 14 under the protocol

**Questions** (fixed before running):
- **K1:** Is K = 14 better than the reference K = 8 for prediction, with and without
  behaviour features?
- **K2:** Does K = 14 change the HMM-vs-n-gram tie?
- **K3:** On `main`'s data, are the 14 modes distinct (parallel_dev's own criterion) and
  reproducible across seeds? How many of parallel_dev's 14 named modes have a
  counterpart?

**Design:**
- K1, K2 use **`configs/experiments/k14_check.yaml`**: CV, 3 seeds.
  - Models: `hmm_hist_all` / `hmm_hist+behavior_all` at K = 8 (cached) vs `_K14`, plus
    `ngram+behavior`.
  - Test was used once by `final_comparison`, so this is a supplementary CV result and
    can never become a test claim.
- K3 uses **`scripts/experiments/exp04_k14_modes.py`**: K = 8 and 14 fitted on all train
  runs, seeds 0–2, with `main`'s HMM settings (`fit_or_load_hmm`, cached). It reports:
  - distinctness: rare modes < 1% of Viterbi steps; near-duplicate pairs with emission
    Hellinger < 0.15 and stay probabilities within 0.10; sticky states with stay ≥ 0.9;
  - stability against seed 0: matched one-to-one by emission Hellinger + stay difference;
    "reproduced" means Hellinger < 0.17 and stay within 0.10, parallel_dev's threshold;
  - the nearest named parallel_dev mode for each state, compared on the 10 shared symbol
    ids (`idle` is ids 10–11), with failed/solved occupancy on train runs, as in
    `hmm_modes.md`;
  - one-to-one coverage of the 14 named modes.

**How to run** (about 15 K = 14 fits at about 8 min each; parallelise the cache fill):

```bash
# fill the cache: 5 folds x 3 workers, one process each
for k in 0 1 2 3 4; do for w in 0 1 2; do
  OMP_NUM_THREADS=1 python -u scripts/prefit_cache.py configs/experiments/k14_check.yaml \
    --fold $k --worker $w --n-workers 3 --seeds 0 1 2 > results/k14_prefit_f${k}w${w}.log 2>&1 &
done; done; wait
python scripts/run_experiment.py configs/experiments/k14_check.yaml --mode cv
python scripts/experiments/exp04_k14_modes.py          # K = 8 / 14, seeds 0-2, train only
```

**Results:** *pending.*

## 5. What this means for the report

- Describe `main`'s parser, splits and K = 8 (the protocol's choice).
- Cite parallel_dev's E0 as a second manual validation round and E5–E7 as an exploratory
  replication: same direction and similar size, on a different pipeline.
- The 14 named modes are a richer description than the 2 stable traps on `main`. Use
  them in the report only as far as §4 (K3) shows that they reproduce on `main`'s data.
- The K disagreement is itself a finding: likelihood and distinctness keep improving with
  K while prediction doesn't (`docs/REPORT_MATERIAL.md` §11b).
