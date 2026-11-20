# 03 — First full run (all 12 shards, revamped parser) — 2026-11-18

First run of steps 03–05 on all 12 shards with the parser from `02_parser_revamp.md`
(12 symbols). Config: `configs/default.yaml` unchanged except `shards: null`.

> **Caveat:** splits were **not frozen** for this run (they were recomputed in
> `02_preprocess.py`). Freezing them (next step) will move some issues between splits, so
> treat these numbers as a full-scale baseline, not the reference result. The AUROCs
> below have **no confidence intervals yet**; that's the evaluation harness's job.

What was run:

```bash
python scripts/03_train_hmm.py
python scripts/04_interpret.py
python scripts/05_early_prediction.py          # val only
```

Data used: HMM fit on **8,000 sampled hmm_train runs** (205k steps, cut to 150 steps
each; `hmm.max_train_runs: 8000`). Model selection on all 12,001 val runs. Interpretation
and the classifier use all clf_train + val runs (~40k). Test was not touched.

---

## 1. Model selection: K = 8, still at the top of the grid

| K | params | train LL/step | val LL/step | BIC | EM iters |
|---|---|---|---|---|---|
| 3 | 41 | −1.392 | −1.362 | 571,359 | 12 |
| 4 | 59 | −1.317 | −1.282 | 540,753 | 28 |
| 5 | 79 | −1.282 | −1.245 | 526,399 | 16 |
| 6 | 101 | −1.266 | −1.231 | 520,338 | 28 |
| **8** | 151 | −1.148 | **−1.121** | **471,610** | 56 |

- Validation log-likelihood and BIC both still improve a lot from 6 to 8 (+0.11 nats/step).
  **We haven't found the best K yet.** The grid must go higher (10, 12, 16, …).
- Val LL is slightly *better* than train LL at every K. This isn't a bug: the train
  sample and val set have different mixes of run lengths, and per-step likelihood depends
  on that mix. Compare K values within a column, not train against val.

## 2. The learned states (K = 8): interpretation

Names come from the emission matrix (what each state emits), the transition matrix (where
it goes next) and the expected dwell time 1/(1−A_kk) (how long it stays).

| State | Emits (main) | Dwell (steps) | Goes to | Name |
|---|---|---|---|---|
| S5 | inspect+ok .84, inspect+err .14 | 7.2 | S0 .06, S4 .05 | **Exploring**: reading and searching the code. 50% of runs start here. |
| S4 | inspect+ok .50, edit+err .44 | 1.9 | S0 .47, S4 .48 | **Attempting an edit**: looks, tries an edit, gets lint-rejected |
| S0 | edit+ok .98 | 1.3 | S2 .71 | **Edit** (one step of an edit→run cycle) |
| S2 | test+err .62, test+ok .22, submit .13 | 1.0 | S0 .56, S4 .21, S5 .19 | **Run/check** (the other half of the cycle) |
| S3 | edit+ok .52, test+ok .29, submit .13 | 53 | (stays) | **Fix-and-verify**: clean edits, clean runs, then submit |
| S7 | edit+err .95 | 22 | (stays) | **Broken-edit loop**: every edit rejected by the linter |
| S6 | inspect+err .83 | 46 | (stays) | **Lost searching**: searches for things that don't exist |
| S1 | test+err .33, other+err .20, inspect+ok .14, test+ok .10 | 41 | (stays) | **Can't run**: environment or tooling failures (bad CLI paths, missing deps) |

There are three short-cycle "working" states (S0, S2, S4) plus exploring (S5), one long
"finishing" regime (S3), and **three long, sticky failure traps (S7, S6, S1)**. Once the
agent enters a trap it stays there for 20–50 steps on average.

### How the states relate to the outcome (Viterbi on clf_train + val)

"Entered" = at least 3 consecutive steps in that state.

| State | Runs entering | Success if entered | Success if not | Median entry step | How entered runs end |
|---|---|---|---|---|---|
| **S7 broken-edit loop** | 12.8% | **5.4%** | 18.5% | **9** | 56% ran out of context |
| **S6 lost searching** | 3.2% | **3.8%** | 17.2% | **6** | 44% ran out of context |
| **S1 can't run** | 4.8% | **7.5%** | 17.3% | **7** | 49% ran out of context |
| S4 attempting edit | 13.0% | 11.8% | 17.5% | 10 | |
| S5 exploring | 75.1% | 15.6% | 20.4% | 0 | |
| S0 edit | 17.7% | 17.6% | 16.6% | 5 | |
| **S3 fix-and-verify** | 13.8% | **22.4%** | 15.9% | 7 | 82% submitted normally |

(S2 never lasts 3 steps in a row; its dwell time is 1.) Base success rate: 16.8%.
Across all runs, 27% end with `submitted (exit_context)`.

Fraction of steps per state (from `04_interpret.py`), failure vs success:
S7 **7.7% vs 1.7%** (4.5×), S6 **2.1% vs 0.3%** (7×), S1 **2.7% vs 1.0%**, S3 6.4% vs 10.1%,
S0 21.6% vs 26.0%, S2 14.8% vs 19.0%, S5 37.5% vs 34.9%.

Biggest transition differences, P(·|failure) − P(·|success):
- S5→S5 **+0.089** and S5→S0 **−0.067**: failing runs keep exploring instead of starting to edit.
- S7→S7 **+0.050** and S7→S0 −0.037: failing runs stay in the broken-edit loop.
- S6→S6 +0.037 and S6→S5 −0.036: they stay lost.
- S4→S0 −0.025 and S4→S4 +0.019: edit attempts that don't go through.

**This is the first real evidence for the explanation goal.** The HMM, trained without
labels, found three failure modes that a person can name and that are visible early:
entering any trap cuts the success rate by 2–4×, and the median entry is at step 6–9,
before t=10. They also line up with an independent signal, `exit_status`: trap runs mostly
end by exhausting the context window, which is what looping looks like.
Example: `tobymao__sqlglot-2591` (failed, 91 steps) enters S1 at step 2 and repeatedly
tries `./sqlglot/sqlglot parse …` → `test+err` → `find / -name sqlglot` → … .
See `results/example_runs.txt`.

## 3. Early prediction (val; positive class = failure)

| t | n_eval | fail rate | context_only | behavior | hmm | hmm+behavior |
|---|---|---|---|---|---|---|
| 3 | 11,923 | 0.84 | 0.564 | 0.600 | 0.586 | **0.611** |
| 5 | 11,541 | 0.84 | 0.565 | 0.636 | 0.595 | **0.643** |
| 10 | 9,114 | 0.86 | 0.561 | 0.676 | 0.653 | **0.682** |
| 15 | 6,668 | 0.91 | 0.551 | 0.680 | 0.644 | **0.688** |
| 20 | 5,263 | 0.94 | 0.549 | **0.708** | 0.656 | 0.705 |
| 30 | 3,497 | 0.97 | 0.527 | **0.722** | 0.677 | 0.717 |

(AUROC. AUPRC with failure as the positive class is 0.87–0.99, close to the base rate, so it
tells us little. We need AUPRC with *success* as the positive class.)

Reading:
- With 538 val issues the numbers are now **stable and sensible**. Context-only is above
  0.5 (it was 0.28–0.44 on 2 shards).
- Behaviour features carry most of the signal: 0.60 at t=3, rising to 0.72 at t=30.
- **HMM features alone carry real signal** (0.59–0.68), but less than behaviour features.
- **HMM + behaviour vs behaviour alone:** +0.006 to +0.011 at t ≤ 15, −0.003 to −0.005 at
  t ≥ 20. Without confidence intervals we **can't claim the HMM adds predictive value yet**.
  The difference is likely within noise.
- At larger t the cohort is mostly failing runs (fail rate 0.94–0.97 at t ≥ 20), so these
  AUROCs are about telling failures apart within a small group of survivors.

### How to read the `05_early_prediction.py` output

Each line looks like `t= 10  behavior  AUROC=0.676  AUPRC=0.925  (n_eval=9114, fail rate=0.86)`.

| Field | Meaning |
|---|---|
| `t` | The classifier sees only the first t steps of each run. |
| feature set | `context_only` = issue length only (a floor); `behavior` = hand-built prefix features; `hmm` = filtered state probabilities + log-likelihood per step; `hmm+behavior` = both. |
| `n_eval` | Val runs **still going after step t**. The group shrinks as t grows (11.9k → 3.5k). |
| `fail rate` | Share of failures in that group. It rises with t because long runs are mostly failures, so **every t is a different population**. |
| `AUROC` | Pick one failing and one successful run from the group: the probability the model ranks the failing one as riskier. 0.5 = chance, 1.0 = perfect. **This is the main number.** |
| `AUPRC` | Precision–recall area with *failure* as the positive class. Its chance level equals the fail rate (0.84–0.97), so it looks high regardless. **Ignore it for now.** It will be replaced by AUPRC with success as the positive class. |

What AUROC 0.68 at t=10 means in practice (behaviour model, val, predictions rebuilt by hand):
if we stopped the riskiest X% of runs that are still going at step 10:

| Stop riskiest | Of those, actually failing | Failures caught | Successful runs lost | Remaining compute saved |
|---|---|---|---|---|
| 5% | 97.1% | 5.6% | 1.0% | 10.3% |
| 10% | 96.4% | 11.2% | 2.7% | 16.2% |
| 20% | 94.9% | 22.0% | 7.5% | 28.3% |
| 30% | 94.0% | 32.6% | 13.3% | 40.5% |
| 50% | 92.3% | 53.4% | 28.4% | 61.3% |

(The base failure rate among these runs is 86.4%.) So a modest AUROC already buys something
useful: stopping the riskiest 10% saves about 16% of the remaining compute and loses under
3% of successful runs. This trade-off curve is what the evaluation harness should report
as standard.

**Caution on reading coefficients.** The behaviour LR's largest coefficients are on the
`frac_*` features (inspect −1.04, edit −0.85, submit +0.81). These fractions sum to 1, so
they are collinear and their individual coefficients **can't be interpreted on their
own**. The LR is a good *predictor* but a poor *explanation*. Explanations should come
from the HMM states and traps (§2), or from a model designed to be interpretable.

## 4. Takeaways

1. The HMM is already **useful for explanation**: three named, early, sticky failure traps
   that agree with `exit_status`. For prediction it is not yet better than hand-built
   features.
2. The HMM features we give the classifier (the filtered state distribution at step t, plus
   log-likelihood per step) may be a poor summary. The traps suggest better ones: *has the run
   entered trap k yet*, *steps spent in trap k so far*, *current dwell time*. All of these can
   be computed causally from filtered posteriors.
3. K is under-explored, and more states may separate the failure modes further.

## 5. What this changes in the plan

- Next: **freeze splits** (as planned), then the **evaluation harness** with issue-level
  bootstrap CIs, so the hmm+behaviour vs behaviour question can actually be answered.
- Added to the backlog: extend the K grid; trap-based causal HMM features; use
  `exit_status` (with the trap analysis above) as a weak check on explanations.

Outputs of this run: `models/hmm_K{3,4,5,6,8}.npz`, `models/hmm_best.npz`,
`results/{hmm_selection,state_occupancy,transition_diff,early_prediction_val}.csv`,
`results/example_runs.txt`, `results/figures/*.png`.
