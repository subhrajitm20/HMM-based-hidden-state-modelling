# 04 — Frozen splits (2026-11-19)

Before this change, `02_preprocess.py` recomputed the issue → split assignment on every
run. The assignment depended on which issues survived parsing (`min_steps`), which
shards the config used, and the seed. So a parser fix could quietly move an issue from
`hmm_train` into `test`. Now the assignment is made **once**, saved, and committed.

## Decision

| Question | Choice | Why |
|---|---|---|
| How to store | **Frozen file + hash fallback** (option D) | Reproducible and balanced; new issues still get a stable split |
| Group by | **Issue** (`instance_id`), as in the proposal | Smooth, balanced splits; matches the "same projects, new issues" deployment. Repository leakage is *measured* rather than designed away (see below) |
| Stratify by | Issue solve rate (bins 0 / ≤.25 / ≤.5 / ≤.75 / ≤1) | Every split gets the same success mix |
| Also frozen | the `hmm_train` / `clf_train` division | A saved HMM stays valid: its training issues can never reach clf_train/val/test |
| Test access | `05_early_prediction.py --eval-split test` needs `--final`; each use is appended to `logs/test_access.log` (committed) | Nobody touches test by accident, and any access is visible in git |

## What was built

- `scripts/00_make_splits.py`: reads **only** `instance_id` and `target` from the raw
  parquet of all 12 shards (80,036 runs, 3,591 issues; no parsing, so no `min_steps`
  filter), assigns splits, and writes `configs/splits.csv`. It refuses to overwrite an
  existing table unless you pass `--force`.
- `configs/splits.csv` (committed, 221 KB): one row per issue. Columns: `instance_id, split,
  repo, n_runs, solve_rate`. The last three are for diagnostics only.
  ```
  instance_id,split,repo,n_runs,solve_rate
  12rambau__sepal_ui-644,clf_train,12rambau__sepal_ui,12,0.0
  15five__scim2-filter-parser-13,val,15five__scim2-filter-parser,48,0.0833
  ```
- `src/hmm_agents/splits.py`:
  - `build_split_table` (used by 00);
  - `load_split_table` (checks for duplicates and unknown names);
  - `assign_splits(instance_ids, frozen, fractions)`: looks issues up; any issue *not* in the
    table gets `hash_split(instance_id)`, which uses SHA-256 → [0,1) → cut at the split
    fractions. It is deterministic and roughly proportional, and 02 prints a warning
    with the count;
  - the build sorts its input first, so the row order of the shards doesn't matter.
- `configs/default.yaml`: new `split.file: configs/splits.csv`. The fractions are now only
  used to build the table and for the fallback; changing them does not move existing
  issues.
- `02_preprocess.py` looks the splits up instead of computing them.
- **Stable `run_id`** (`data.py`): `shard × 100,000 + row index in the raw shard`. Before,
  it was `0..N-1` after filtering, so it changed whenever the parser dropped a run. The
  evaluation harness will join saved predictions on `run_id`, so it has to be stable.
  Example: shard 3, row 17 → `run_id = 300017`.
- `tests/test_splits.py` (5 tests):
  - the build is deterministic and doesn't depend on row order;
  - proportions are within ±0.02;
  - dropping runs or issues never moves an issue;
  - the hash fallback is stable and proportional;
  - the committed table is valid.

## Result

```
           issues  repos   runs  run_success  issue_solve_rate
hmm_train    1257    648  27204        0.170             0.098
clf_train    1256    641  28132        0.167             0.098
val           539    334  12109        0.163             0.098
test          539    345  12591        0.166             0.098
```
These are raw run counts. After parsing with `min_steps=2`, `runs.parquet` has 79,929
runs: hmm_train 27,165 (17.1% success), clf_train 28,094 (16.7%), val 12,094 (16.3%),
test 12,576 (16.6%). All 3,591 issues were found in the table (no hash fallback used).

**Compared with the old (unfrozen) splits used in `03_first_full_run.md`:** the seed is the
same, so only **2.7% of issues moved** (97 of 3,591). They moved because solve rates are
now computed on all raw runs rather than on parsed runs, which shifts a few issues across
stratum boundaries. 12 issues went from hmm_train to val or test, so **the old `models/`
are stale** and 03–05 must be re-run. The numbers in 03 stay roughly valid as a guide
but are not the reference.

## Grouping by issue: what to watch for

With issue grouping, **the repository is the main leak.** Different issues from the same
repository share code layout, test commands, CLI names and typical difficulty. A model
can learn "dvc runs that do X tend to fail" and carry that to a val issue from dvc.

How big the exposure is:
- **74.0% of val issues** (74.2% of test) come from a repository that also has issues in
  training.
- The big repositories are spread across all splits roughly in proportion (shares by
  split):

  | repo | clf_train | hmm_train | val | test |
  |---|---|---|---|---|
  | iterative__dvc (258 issues) | .36 | .34 | .16 | .15 |
  | pydantic__pydantic (200) | .34 | .34 | .20 | .12 |
  | tobymao__sqlglot | .32 | .37 | .15 | .15 |
  | sqlfluff__sqlfluff | .43 | .29 | .12 | .16 |

What we do about it:
1. **Never use the repository as a feature** (hard rule 7 in CLAUDE.md). The parser uses
   the repo name only to recognise the repo's own CLI as `test`. That is a parsing rule,
   not an identity feature.
2. **Measure the leak instead of guessing.** Val has a natural **unseen-repo cohort**:
   140 issues / 2,990 runs whose repository has no issues in training, against 399
   issues / 9,119 runs from seen repositories. The evaluation harness will report AUROC
   on both. If unseen ≈ seen, the leak doesn't matter. Caveat: unseen-repo issues are
   almost all from one-issue repositories (median repo size 1 vs 9), which are a
   different population, so a gap is suggestive rather than proof.
3. **Keep CIs at issue level** (bootstrap over issues). A stricter check, clustering the
   bootstrap by repository, is cheap to add if the cohorts differ.
4. If the unseen-repo gap turns out large, a repository-grouped split can be added as a
   *second* evaluation without touching this table. Nothing here blocks that.

## How to use

```bash
python scripts/00_make_splits.py      # already done; refuses to run again (table exists)
python scripts/02_preprocess.py       # looks splits up; warns if any issue was hash-assigned
python scripts/05_early_prediction.py --eval-split test            # refused
python scripts/05_early_prediction.py --eval-split test --final    # final report only; logged
```
