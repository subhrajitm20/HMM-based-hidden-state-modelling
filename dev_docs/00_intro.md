# 00 — Project intro

> CSE 250A course project. Source of truth for the original plan:
> `CSE250A Project Proposal.pdf` (repo root). This file says what we are building and why,
> in more practical terms.

## The question

AI coding agents fix GitHub issues by looping: look at files, edit code, run it, look again,
and finally `submit`. Many runs fail, and often the failure is visible in the agent's
*behaviour* long before the run ends: it searches for things that don't exist, keeps
breaking its own edits, or loops on a failing script.

We want to answer two questions:

1. **Early prediction.** From only the first *t* steps of a run, can we tell it will fail?
2. **Explanation.** Can we say *why*? That means naming the behavioural pattern (the
   "state" the agent is stuck in) that signals failure, in a way that would help catch
   failures in future runs.

Both answers must come from behaviour alone: what the agent did and how the
environment responded. They must not come from which model is acting or from the
issue itself (beyond simple context such as how long the issue text is).

## Data

[`nebius/SWE-agent-trajectories`](https://huggingface.co/datasets/nebius/SWE-agent-trajectories),
CC BY 4.0. Each row is one agent run on one GitHub issue:

| field | meaning |
|---|---|
| `instance_id` | the issue, `owner__repo-<number>` |
| `model_name` | the acting LLM (`swe-agent-llama-8b/70b/405b`, nothing else) |
| `trajectory` | list of messages: system, issue, then alternating `ai` (thought + one command) / `user` (environment output) |
| `target` | `True` if the final patch solved the issue |
| `exit_status` | how the run ended (`submitted`, `exit_context`, `early_exit`, …). **Never a feature**: it leaks the outcome. It may serve as a weak label for *failure type*. |

All 12 shards: **79,929 usable runs, 3,591 issues, 16.8% solved.** There are about 22 runs
per issue, and 93% of the runs come from `llama-70b`.

## Approach

```
raw trajectory ──parser──▶ step symbols ──▶ model ──▶ P(fail | first t steps) + explanation
                 (action × ok/err)          (HMM first, others later)
```

1. **Parse** every step into a symbol: action (`inspect`, `edit`, `test`, `submit`,
   `idle`, `other`) × outcome (`ok` / `err`). Also extract per-step side information
   (files viewed or edited, tests passed, …). See `02_parser_revamp.md`.
2. **Model.** The first baseline is a categorical HMM fitted with Baum-Welch, *without
   labels*. Its hidden states are behaviour modes (e.g. "exploring", "edit/run loop"). Later
   models (HSMM, IO-HMM, GRU/transformer, …) plug into the same pipeline.
3. **Predict.** Forward-filtered state probabilities at step *t* plus hand-built behaviour
   features go into a logistic regression that predicts failure.
4. **Explain.** Name the states, compare how much time successful and failed runs spend in
   each state and how they move between states, and decode example runs.

## Ground rules (these keep the results honest)

- Splits are **by issue**: every run of an issue is in exactly one split. The splits are
  `hmm_train` (unsupervised model fitting), `clf_train` (classifier), `val` (every modelling
  decision), and `test` (**touched once, at the very end**).
- Prediction at prefix *t* uses **only steps 1..t** and only causal inference (forward
  filtering). Viterbi and smoothing look at future steps, so they are for interpretation only.
- At prefix *t* we score only runs with **more than t steps**, so a prefix never contains
  the final step.
- The acting model's name is never a feature. Features are z-scored *within* each acting
  model instead.

## What "success" means for this project

**Prediction:**
- AUROC at each prefix length, with issue-level bootstrap confidence intervals.
- Compute saved vs. successful runs lost, if failing-looking runs were stopped early.
- Earliness: the smallest *t* at which AUROC reaches a target.
- Calibration.

**Explanation:**
- States that are stable across random seeds.
- Agreement with hand-labelled failure reasons and with `exit_status`.
- Named failure modes that predict failure on held-out data.

**The bar for a new model:** beat the *behaviour-features + logistic regression* baseline
(not just the HMM), or match it while giving better explanations.
