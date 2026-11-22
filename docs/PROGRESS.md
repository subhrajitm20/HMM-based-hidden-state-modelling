# Project progress: plain-language overview

*Last updated 2026-11-19.* This page explains what the project does, what has been
built so far and where it stands. It is written for someone new to the project, who may
not know what an HMM is. For the detailed design log (every decision, with data
examples), see `dev_docs/00`–`08`. The to-do list is `docs/CHECKLIST.md`. For the working agreement used by agents, see
`CLAUDE.md`.

---

## 1. The problem

AI coding agents (here SWE-agent, driven by Llama models) are given a GitHub issue ("this
function crashes when…") and try to fix it on their own. They work by running commands in a
terminal, one at a time: open a file, search for a word, edit a line, run a test. One
attempt, from start to finish, is a **run**.

Most runs fail: only **16.8%** succeed. Failed runs often go on for dozens of steps, burning
compute and money before they give up.

We want two things:
1. **Predict early.** After watching only the first *t* steps (say 10), estimate whether the
   run will fail, so hopeless runs can be stopped.
2. **Explain why.** Not just "risk = 0.9", but "it's stuck in a loop where every edit is
   rejected". The explanation helps people fix the agent and recognise the same failure
   later.

We only use **behaviour**: which commands the agent ran and whether they errored. We never
look at the code it wrote.

## 2. The data

`nebius/SWE-agent-trajectories`: **79,929 runs** on **3,591 GitHub issues**, about 22 runs
per issue, median 17 steps per run. Each run is a log of messages: the agent says a
command, and the environment replies with output.

## 3. Turning logs into an alphabet (the parser)

A model can't read raw terminal logs, so each step is compressed into one **symbol** from
a 12-letter alphabet.

- **Action** (6): `inspect` (look or search), `edit`, `test` (run code), `submit`,
  `idle` (does nothing useful, e.g. `sleep`), `other`.
- **Outcome** (2): `ok` or `err`.

A run becomes a short string like
`inspect+ok, inspect+ok, edit+err, edit+err, edit+err, test+err, …`

Getting this right took real work:
- **Chained commands:** `cd repo && python test.py` is a *test*.
- **Timeouts and shell errors** count as errors.
- **The repository's own command-line tool:** running it counts as a test.

A hand check found 145 of 150 steps correct. Ambiguous choices (is an empty search an
error?) were settled by a small experiment, not by guessing. Every rule has a unit test.
*Details: `dev_docs/02_parser_revamp.md`.*

## 4. Fair splits

To measure honestly, a model must be tested on data it never saw. We split **by issue**:
all runs of one issue go into the same bucket. Otherwise the model could memorise "issue
X is hard" and look smarter than it is.

| Split | Issues | Used for |
|---|---|---|
| `hmm_train` | 1,257 | training the HMM |
| `clf_train` | 1,256 | training the classifier that predicts failure |
| `val` | 539 | comparing ideas; every decision is made here |
| `test` | 539 | touched **once**, at the very end |

The split is **frozen** in `configs/splits.csv`, so code changes can never move an
issue from training into test. Scoring `test` requires an explicit `--final` flag and is
logged.

We also checked whether the model cheats by recognising the *repository* (different issues
from the same project look alike). It doesn't: runs from repositories never seen in
training score just as well. *Details: `dev_docs/04_frozen_splits.md`.*

## 5. The HMM, in plain terms

A **Hidden Markov Model** assumes the agent is always in some hidden *mode* that we can't
see directly. We only see its actions.

> Analogy: you watch someone in a kitchen. You don't see their intention ("prepping",
> "cooking", "panicking because something's burning"), but you see their actions
> (chopping, stirring, opening windows). From the pattern of actions you can guess the
> hidden mode.

From data, the HMM learns three things:
1. **Which actions each mode produces.** "Exploring" mostly emits `inspect+ok`.
2. **How modes follow each other.** After exploring, agents often start editing.
3. **How long each mode lasts.** Some last one step; others trap the agent for 30.

**Nobody tells the HMM what the modes are, or which runs succeeded.** It discovers them
from the symbol strings alone. We then name each mode by looking at what it emits.

The number of modes, **K**, is chosen by us (see Q2 below). The HMM is trained with an
algorithm called **EM**, which starts from a random guess and improves step by step. It can
get stuck in a mediocre solution, so we run it from 10 random starts and keep the best.

## 6. What the HMM found: failure traps (the "explain why" half)

| Mode | What it looks like | Success if the run enters it |
|---|---|---|
| Exploring | reading and searching code | 15% (normal) |
| Edit / run-check | the normal edit → run cycle | ~20% (healthy) |
| Attempting an edit | edits half rejected | 11% |
| **Broken-edit loop** | every edit rejected by the linter, again and again | **4.5%** |
| **Lost searching** | searching for things that don't exist | **4.0%** |
| **Can't run** | environment or tooling keeps failing | **7.2%** |
| **Stuck re-running** | re-running failing code, idling | **8.7%** |

The bold rows are **failure traps**:
- they're sticky: an agent stays 25–75 steps on average;
- entering one cuts the success chance from 17% to 4–9%;
- runs typically enter them at **step 5–9**, early enough to act on;
- their runs usually end by **running out of context**, which is what an endless loop
  looks like.

**The same traps appeared in all three independent HMM fits**, which is strong evidence
they are real behaviour patterns. *Details: `dev_docs/05`, `07`.*

## 7. Predicting failure

For each prefix length t (3, 5, 10, 15, 20, 30), we take the first t steps of every run
still going and compute features:
- **Context:** issue length only. A deliberately weak floor.
- **Behaviour:** hand-built counts, e.g. error rate, repeated commands, files edited,
  whether a test passed.
- **HMM:** what the HMM believes about the run so far.

A **logistic regression** turns the features into a probability of failure.

One strict rule: features at step t may use **only steps 1..t**. The HMM computes its
beliefs step by step (**filtering**), which respects this.

## 8. How we measure: the evaluation harness

**AUROC**, the main score: pick a random failing run and a random successful run, and
AUROC is how often the model rates the failing one as riskier. 0.5 = coin flip, 1.0 =
perfect.

Early results differed by about 0.01, so we built a reusable harness to tell real
differences from luck:
- **Confidence intervals:** recompute every score on 1,000 reshuffled sets of *issues*
  and see how much it wobbles.
- **Paired comparisons:** score two methods on the *same* reshuffles. This cancels most
  of the noise and detects differences of about 0.01–0.02.
- **Stopping trade-off:** "if we stop the riskiest 10% of runs, how many successful runs
  do we kill, and how much compute do we save?" This is the number a user cares about.
- **Calibration:** does "80% risk" really mean 80%?

Any future model only has to output "run, step t, probability of failure", and it is
scored identically. *Details: `dev_docs/06_evaluation_harness.md`.*

## 9. How the prediction results developed

1. **Behaviour features work, from about step 10.** AUROC 0.68 at t=10, 0.71 at t=30,
   against about 0.55 for the issue-length floor. Before step 5 there's little signal.
2. **The first HMM features added nothing.** They only said which mode the agent is in
   *right now*. Even a much better-fitting HMM didn't help.
3. **Diagnosis.** On long runs, these HMM features got *worse* the more steps we saw. A run
   that spent 10 steps in a trap and just left it looked healthy, because the features
   had **no memory**.
4. **Fix: trap-history features.** For each mode: the share of the run spent in it, whether
   it was ever likely, and whether the run entered it. Plus how long the agent has been
   stuck, and how often it switches modes.
5. **Result:** the HMM now **beats behaviour features alone**, by +0.02 AUROC at t=10 and
   +0.04 at t=30, confirmed by the paired test at 4 of 6 prefix lengths. In practice,
   stopping the riskiest 10% at step 10 kills only 2.3% of successful runs (was 3.4%)
   and saves 18% of the remaining compute.

Current best (val): **`hmm_hist+behavior`**, AUROC 0.703 at t=10 and 0.757 at t=30.

6. **Re-checking it properly** (`docs/PROTOCOL.md`, `dev_docs/10`). That result was found
   by looking at val, so we re-tested it by cross-validation inside the training data,
   which played no part in the design. Two new things made this test fairer:
   - every model now gets the same training data;
   - there's a new, simple baseline that just counts how often each symbol and each pair
     of consecutive symbols occurred (an **n-gram** summary).

   Results:
   - **Confirmed:** trap-history HMM features beat behaviour features, +0.014 AUROC at t=10
     with the interval above 0, and the gap grows at larger t.
   - **But** the simple n-gram summary does just as well, and slightly better at t=20.
     So, *for prediction*, everything the HMM features add can also be got by counting
     symbol pairs. The HMM's distinctive value is that its states have **names**
     (traps), which the 156 n-gram weights don't. Part of the n-gram's edge may be data:
     its classifier trained on twice as many runs as the HMM model's, because the HMM
     model gives half its data to the HMM. That is the next thing to check.

   The one pre-declared val check agreed: the HMM beats behaviour (+0.021 at t=10), and
   it ties with the n-gram summary at every t.

7. **Was the n-gram tie fair?** (`dev_docs/12`) No: the n-gram classifier had twice the
   training data. With equal data, the HMM ties with n-grams up to step 20 and is better at
   steps 5 and 30. Adding n-grams to the HMM adds nothing, and trigrams don't help either.
   So the HMM's 26 trap-history features carry everything 156 n-gram features do, and they
   have names. The HMM model's real handicap is data: it splits its training runs between
   fitting the HMM and fitting the classifier. Fixing that is next.

Current best: **`ngram+behavior`** ≈ **`hmm_hist+behavior`**: AUROC ≈ 0.68 (CV) / 0.70
(val) at t=10.

8. **Bad run, or hard issue?** (`dev_docs/13`) Each issue has about 22 runs, and some
   issues are much harder than others. The usual AUROC compares failing and successful
   runs from *any* issues. So a model scores well just by noticing "this issue looks
   hard", without telling a bad run from a good one on the *same* issue. We now also
   report **within-issue AUROC**, which only compares runs of the same issue.
   - At t=10 every model drops to about **0.59 within issue** (from 0.66–0.68). That
     matches a recent paper on this same dataset (arXiv 2610.05572).
   - The HMM features' gain at t=10 is **entirely issue-level**: +0.014 pooled, but −0.010
     [−0.027, +0.007] within issue. They help recognise hard issues early, not bad runs.
   - By t=30 the sequence features (HMM or n-gram) gain about +0.04 within issue as well,
     but the intervals still include 0. Run-level signal shows up later in a run.

   Nothing is wrong with the earlier results; they answer a different question. From now
   on every comparison reports both numbers.
*Details: `dev_docs/08_trap_history_features.md`, `dev_docs/10_confirm_trap_features_cv.md`.*

## 10. Status

**Done**
- A reliable, tested parser.
- Frozen, fair splits.
- An HMM that finds reproducible, nameable failure traps.
- An evaluation harness with confidence intervals.
- Calibrated predictions.
- HMM features that measurably improve early prediction over behaviour features (matched, not beaten, by an n-gram baseline).

**Known weak spots**
- HMM training is fragile: only 1 of 10 random starts finds the best solution at K=8.
- K has not really been chosen yet (Q2).
- Individual classifier weights are hard to read, because related features overlap.
- Everything is measured on `val`; the `test` run is still ahead.

**Next**
1. Cleaner explanations: fewer, non-overlapping features per mode.
2. A proper choice of K (Q2), with better HMM initialisation.
3. Stronger classifiers on the same features (LightGBM); later, hybrid neural-HMM
   models.
4. Hand-label about 50 failed runs and check the traps match human judgement.
5. The final run on `test`.

---

## Questions and answers

### Q1. How are we handling the success vs failure imbalance?

The data is imbalanced: 83% of runs fail. It gets more extreme as t grows, because runs
that are still going are mostly failing (96.5% at t=30). It's also lumpy by issue:
**76.7% of issues are never solved by any run.** On val, the number of successful runs
still going falls from 1,970 at t=3 to 1,257 at t=10, 301 at t=20 and 124 at t=30.

Here's how each part of the pipeline deals with that.

| Where | What we do | Why |
|---|---|---|
| **Splits** | stratified by issue solve rate | every split has the same success ratio (16.3–17.1%), so results aren't distorted by a lucky split |
| **Main metric** | AUROC | it compares *pairs* (one failure, one success), so it doesn't depend on the ratio. A model that always says "fail" scores 0.5, not 83% |
| **Secondary metric** | AUPRC with **success as the positive class** | it focuses on the rare class; chance = success rate (16% → 3.5%), so it shows real skill. The old failure-positive AUPRC looked high (0.87–0.99) even for useless models, so we dropped it |
| **Calibration** | Brier compared with `brier_prior` (the score of always predicting the base rate) | a model must beat "just say 83%" |
| **Classifier** | plain, unweighted logistic regression | we first used `class_weight="balanced"` (a common fix for imbalance). It made probabilities wrong (Brier 0.22 vs 0.11) and **did not change ranking at all** (AUROC within ±0.001). For ranking-based decisions, reweighting buys nothing |
| **Decisions** | "stop the riskiest q% of runs", not "stop if p > 0.5" | a fixed threshold is meaningless when the base rate is 86–97%; a quantile rule works for any imbalance |
| **Uncertainty** | issue-level bootstrap CIs | with only 124 successes at t=30 the scores are noisy, and the CIs show that honestly (±0.05 there vs ±0.035 at t=10) |

We deliberately do **not** oversample or use SMOTE. They help classifiers that ignore the
minority class. Ours ranks well already, and synthetic copies of sequences would add
artefacts.

**Where imbalance could still hurt: the HMM.** It's trained without labels on runs that
are 83% failures, so it spends most of its modes describing failure behaviour, while
successful behaviour gets lumped into a few modes. Options if this matters:
- train on a success-balanced sample of `hmm_train`;
- train separate HMMs for successful and failing runs and compare likelihoods;
- add states (larger K), giving success patterns room.

These are on the list, not done.

**So is the imbalance a problem, and what exactly is the cost?** Not for bias: the model
doesn't ignore successes, and nothing is distorted. **The real cost is statistical power.**
What we can measure is limited by the *successful* runs, and those are fewer than they
look, because they cluster in a few issues:

| t | successful val runs still going | val issues with such a run | share from the top-10 issues |
|---|---|---|---|
| 3 | 1,970 | 126 | 29% |
| 10 | 1,257 | 121 | 31% |
| 20 | 301 | 91 | 40% |
| 30 | 124 | **53** | **45%** |

Only 126 of the 539 val issues have *any* successful run. At t=30, the "success" side of
every metric rests on 53 issues, almost half of it on 10 of them. So:
- **confidence intervals widen with t** (±0.05 at t=30), and small real gains at large
  t can't be detected;
- **results at large t can hinge on a handful of issues.** The issue-level bootstrap
  accounts for this, which is exactly why it exists;
- the HMM's states lean towards failure behaviour (above);
- calibrated probabilities carry little information beyond the base rate (Brier skill
  0–4%).

None of this is fixable by reweighting. Only more successful runs (more data) would help.
The practical answer: **put the primary endpoint at t=10**, where power is reasonable
(121 issues), and treat large-t results as secondary.

### Q2. K = 8 is almost always chosen. Is that only because it's the largest K we try?

**Yes.** We pick K by validation log-likelihood (how well the HMM predicts unseen runs),
and that has improved with every increase of K we've tried:

| K | 3 | 4 | 5 | 6 | 8 |
|---|---|---|---|---|---|
| val log-lik / step | −1.359 | −1.279 | −1.250 | −1.159 | **−1.112** |

So "K = 8" means "at least 8", not "8 is best". This is expected. We have 200k+ training
steps and a K=8 model has only 151 parameters, so the data can support many more states,
and likelihood will keep rising until K is large. BIC (which penalises complexity) is also
still falling at 8.

There's a second problem: the jumps are uneven (K=6 is suspiciously good) because **EM is
luck-dependent**. At K=6 and 8, only 1 of 10 random starts found the best solution, so
part of the K-to-K difference is lucky starts, not K.

**A better way to choose K.** For this project, likelihood alone is the wrong target.
We want a K that **predicts well** and gives **states we can name and trust**. The plan:

1. **Extend the grid** (8, 10, 12, 16, 20) with **better initialisation**, e.g. start from
   clusters of short symbol windows, or grow K by splitting the busiest state. That way
   each K is compared at its own best fit, not at a lucky one.
2. **Prediction criterion:** for each K, compute the AUROC of the trap-history model by
   **cross-validation inside `clf_train`**. Not on val: picking K on val and then
   reporting val would be optimistic.
3. **Stability criterion:** fit each K from several seeds, match states by what they emit,
   and count how many states reappear. Only stable states are trustworthy explanations.
4. **Pick the smallest K** that's within noise of the best prediction score **and**
   whose traps are stable. Report the likelihood curve too, looking for where it
   flattens (the "elbow") rather than its maximum.

A principled alternative is a **sticky HDP-HMM**, a Bayesian HMM that infers the number of
states from data and favours staying in a state (good for traps). It's more complex to
implement, so we'll keep it as an option.

### Q3. Should we train separate HMMs for successful and failing runs?

**No, at least not fully separate ones.** Two separately trained HMMs have unrelated
states: "state 3" means different things in each, so you can't say "failing runs spend
more time in the broken-edit loop". There's no shared loop to compare, and you'd have
two unrelated stories. Further downsides:
- unequal data (the success HMM gets about 17% of runs) makes differences partly a
  data-size effect;
- prediction becomes a likelihood ratio, which is noisy exactly at early t, where both
  models explain the first steps equally well;
- it needs labels, so the traps are no longer discovered without supervision;
- the ratio needs prior correction and tends to be overconfident.

**Better: one HMM with shared emissions but class-specific transitions.** Both classes use
the same modes (same meaning) and differ only in how they move between them. That gives
the cleanest contrast: "failing runs go from exploring into the broken-edit loop 3× more
often". It's checklist item 16. The current setup (one unsupervised HMM plus a classifier,
plus the transition-difference table) is a cheap version of the same idea.

### Q4. If longer memory (trigrams, HMM states) doesn't help, is that specific to this dataset?

Partly. The precise conclusion would be: *ordering beyond adjacent pairs doesn't help predict
failure, for these runs, in this representation, at this precision.*

- **History matters; we're testing ordering.** Bigram counts cover the whole prefix
  (order-insensitive memory). Trap-history features already beat current-state features,
  so the history of what happened clearly matters. The open question is whether the
  *order* of events beyond adjacent pairs adds anything.
- **The alphabet is coarse.** 12 symbols keep only action type and ok/err. Long-range
  patterns in *content* (returning to a file abandoned 15 steps ago, the same error
  recurring after a "fix") are invisible to both bigrams and our HMM.
- **The runs are short.** Median 17 steps, prediction at t ≤ 30.
- **The scaffold makes failures local.** SWE-agent's linter-gated edit tool produces
  tight loops (`edit+err → edit+err`) that bigrams catch directly. Other scaffolds or
  stronger models may fail more slowly (drifting off-task). 93% of runs are one model.
- **The HMM's memory is short anyway.** A first-order chain over 8 states forgets within a
  few steps unless it sits in a sticky trap. A GRU (checklist item 19) is the real test of
  long memory.
- **"Doesn't help" means "not by more than about 0.01 AUROC"** (CV precision).

Probably general:
- failure is visible early from behaviour;
- failure-mode history beats the current mode;
- agents fall into sticky loops.

Probably specific:
- the size of the gains;
- that bigrams suffice;
- *which* traps appear.

To strengthen the claim:
- a GRU;
- richer symbols (file or error identity);
- per-agent cohorts;
- ideally, the same pipeline on trajectories from a different agent scaffold.

### Q5. Could the chosen features favour some models over others?

Yes, and it's worth keeping two questions apart: the **representation** (what a model
receives) and the **model** (what it does with it).

- **Information is equal by construction.** Every model only receives `prefix_view`, so
  every model has access to the same underlying data.
- **Feature design is not neutral.**
  - The 15 behaviour features are aggregate counts designed for a logistic regression
    (picked from domain intuition in the proposal, not tuned on our data).
  - Sequence models get the 19-D per-step encoder (`dev_docs/11`), designed to carry the
    same raw information.
  - Gap: issue length isn't in the per-step encoder, so give it to sequence models as a
    static input.
- **The HMM is information-handicapped.** It only sees the 12 symbols, not repeated
  commands, file novelty or the parser flags. That makes its parity with behaviour and
  n-gram features more notable, and it suggests an HMM with emissions over the richer
  encoding.
- **Considered and declined (2026-11-20):** a protocol rule to report every new model
  both on the shared step encoding alone and with the behaviour aggregates added. Not
  adopted. Keep the caveat in mind when interpreting a gain: it may come from the
  features a model sees, not from the model.

### Q6. Are HMM features useful for prediction, apart from interpretation?

Modestly. They're as good as the best simple alternative, not better (`dev_docs/10`, `12`).

- **Versus behaviour features only:** +0.014 to +0.021 AUROC at t=10 (CV and val).
- **Versus n-grams at an equal data budget:**
  - a tie at t ≤ 20;
  - HMM slightly better at t=5 (+0.006);
  - the HMM adds +0.019 on top of n-grams at t=30 (long runs only).
- **Compact:** 26 HMM features carry what 156 n-gram features do. N-grams add nothing to
  the HMM.

In short: a compact, interpretable sequence summary with n-gram-level prediction and a
small edge on long runs. Its distinctive value is explanation. Still to come: the full
data budget (checklist 7c) and an HMM over the richer per-step encoding.
