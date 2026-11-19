# 02 — Parser revamp (2026-11-18)

The parser (`src/hmm_agents/parsing.py`) turns each raw trajectory into a list of steps.
Every model in this project sees the data only through it, so a wrong label here becomes
a wrong state, a wrong feature and a wrong explanation downstream. This doc covers how we
checked it, what we changed (with real examples), and the two design decisions we settled
by experiment.

---

## 1. What the parser decides, step by step

A raw run is a list of messages:

```
system   (prompt, empty in this dataset)
user     "We're currently solving the following issue ... ISSUE:\n<issue text>\nINSTRUCTIONS: ..."
ai       "<thought> ```\n<command>\n```"          ┐ one STEP
user     "<environment output>"                    ┘
ai       ...
user     ...
ai       "``` submit ```"                           (last step: no output follows)
```

For **every step** the parser makes five decisions:

| # | Decision | Rule | Can go wrong when… |
|---|---|---|---|
| 1 | **Pairing** | an `ai` message plus the `user` message right after it = one step | roles don't alternate, or output is missing |
| 2 | **Command** | content of the *last* fenced code block in the `ai` message | there are several blocks, or none |
| 3 | **Action** | `inspect / edit / test / submit / idle / other`, from the command | commands are chained, called by full path, the repo's own CLI, … |
| 4 | **Error** | did the output show a failure? (rules differ per action) | file listings contain the word "Error"; failures have unusual wording |
| 5 | **Side fields** | `viewed_file`, `edited_file`, `test_passed`, `no_match`, `success_msg`, issue text | feed the behaviour features |

The HMM's symbol is `action+ok` or `action+err`. With 6 actions that's **12 symbols**;
`submit+err` and `idle+err` are (nearly) never seen.

---

## 2. Worked example (real run)

`iterative__dvc-7501`, `swe-agent-llama-70b`, **failed**. The issue: "`dvc pull` gives an
unclear error message when remote support (e.g. S3) is not installed."

| # | Command (1st line) | Environment output (start) | Old label | New label | Why it changed |
|---|---|---|---|---|---|
| 0 | `create reproduce.py` | `[File: /dvc/reproduce.py (1 lines total)]` | edit+ok | edit+ok | |
| 1 | `edit 1:1` … | `[File: /dvc/reproduce.py (25 lines total)] 1:import subprocess…` | edit+ok | edit+ok | |
| 2 | `python reproduce.py` | `Requirement already satisfied … Traceback (most recent call last)` | test+err | test+err | |
| 3 | `rm -r .dvc` | `Your command ran successfully and did not produce any output.` | edit+ok, **edited=`reproduce.py`** | edit+ok, edited=None | `rm` doesn't edit the open file (decision 5) |
| 4 | `subprocess.check_call(["dvc", "init"])` | `/bin/bash: line 1: syntax error near unexpected token` | **other+ok** | other+**err** | Python typed into bash is a failure (decision 4) |
| 5 | `dvc init` | `Initialized DVC repository.` | **other**+ok | **test**+ok | `dvc` is the repo's own CLI → execution (decision 3) |
| 6 | `dvc add dataset.txt` | `To track the changes with git, run: …` | **other**+ok | **test**+ok | same |
| 7 | `dvc remote add -d myremote s3://mybucket` | `Setting 'myremote' as a default remote.` | **other**+ok | **test**+ok | same |
| 8 | `dvc push` | `ERROR: failed to push data to the cloud - URL 's3://' is supported but requires these missing dependencies` | **other+ok** | **test+err** | repo CLI, and `ERROR:` at line start is a failure |
| 9 | `pip install s3fs boto3` | `… ERROR: pip's dependency resolver does not currently take … Successfully installed …` | test+ok | test+ok | (pip's notice is *not* a failure, see §3.3) |
| 10 | `dvc push` | `Traceback (most recent call last): …` | other+err | **test**+err | repo CLI |
| 11 | `submit` | — | submit+ok | submit+ok | |

Old symbol sequence: `E+ E+ T- E+ O+ O+ O+ O+ O+ T+ O- S`
New symbol sequence: `E+ E+ T- E+ O- T+ T+ T+ T- T+ T- S`

The old version reads as *"the agent mostly did unknown things that all worked"*. The new
one reads as *"the agent ran the project, hit the bug, failed to fix the environment, and
submitted anyway"*, which is what actually happened.

---

## 3. How we checked, and every change (with examples)

### 3.1 Dataset-wide structural audit (decisions 1–2)
We scanned all 353k steps in shards 0–1:
- roles always alternate, and the issue message is always first and always parsed;
- the last `ai` message (`submit`) has no output, which is expected;
- 1,745 messages contain several code blocks. In every case we checked, the last block
  is the command that was run. **No change needed.**

### 3.2 Action changes (decision 3)

| Change | Example | Old → New | Scale (shards 0–1) |
|---|---|---|---|
| **Chained commands** take the most "active" part: submit > test > edit > inspect > other > idle. Quoted `\|`/`;` don't split. | `cd /repo && python reproduce.py` | inspect → **test** | ~900 commands |
| | `mkdir out && touch out/a.py` | edit → edit | |
| | `search_dir "a\|b" src` | inspect → inspect (quote respected) | |
| **Repo's own CLI** = execution (command name matches the repo in `instance_id`) | `dvc push` in `iterative__dvc-*`; `beet import` in `beetbox__beets-*`; `pierone login` in `*__pierone-cli-*` | other → **test** | 26% of all "other" |
| **Tools called by full path** use the basename | `/opt/conda/envs/aqtinstall/bin/python reproduce_bug.py` | other → **test** | |
| **Read-only text tools** | `sed -n '10,20p' a.py`, `awk …` | other → **inspect** (`sed -i` stays edit) | |
| **Redirects** only count as writing a file for a real target | `cat setup.py 2>/dev/null` | edit → **inspect** | |
| | `echo "notes" > findings.txt` | edit → edit | |
| **New `idle` action**: commands that do no work | `echo "Waiting for further instructions"`, `echo Session ended.` | other → **idle** | 0.55% of runs |
| | `sleep 30`, `wait for the administrator to end the session` | other → **idle** | |
| | `end_of_session`, `end`, `exit`, `quit` | other → **idle** | |
| | `echo $PATH`, `echo "$(</repo/foo.py)"` (reads something) | other → **inspect** | |

Why `idle`: in derailed runs the agent stops working and narrates or waits. Runs that
contain an idle step succeed **5.6%** of the time vs **16.8%** overall. That's a
clear-cut, easy-to-explain failure mode, and before this change it was mixed in with
everything else in "other".

What's left in `other` (also nearly always failures): environment setup (`apt-get`,
`conda`, `wget`, `curl`), tools that don't exist (`search_google`, `browse`,
`search_web`), and code typed into bash (`import x`, `from a import b`). These could become
their own actions later if they turn out to matter for explanations.

### 3.3 Error-flag changes (decision 4)
For each (action, error) group we tabulated the most common first output lines, to see
which rule fired and what was missed.

These failures were labelled **ok** and are now **err**:

| Output (example) | Action | Applies to |
|---|---|---|
| `EXECUTION TIMED OUT` (after `python reproduce.py`, or even `open pika/…`) | test, inspect, edit, other | all actions, first lines |
| `/bin/bash: line 1: syntax error near unexpected token '('` (code typed into bash) | other | all |
| `unexpected EOF while looking for matching '"'` | other | all |
| `/usr/bin/python: No module named sqllineage.__main__` | test | test/other |
| `==== 1 error in 0.31s ====`, `ERROR tests/test_x.py` (pytest collection error) | test | test/other |
| `usage: asv [-h] [--verbose] …` (program printed its usage → bad call) | test | all |
| `mkdir: cannot create directory 'x': File exists`, `Permission denied`, `Is a directory` | edit, other | all |
| `Error: <line> must be less than or equal to 8` (after `goto 254`) | inspect | inspect |
| `· No executable found for python 2.7` (asv) | test | test/other |

Guards added so that these rules don't create *new* false errors:
- The shell-failure check is skipped when the output is a file view (`[File: …]`) or
  search hits (`Found N matches`). Those echo code, which can contain anything, e.g.
  `raise Exception('Permission denied')`.
- `Found 0 errors` doesn't count (only `[1-9]… errors`).
- `ERROR: pip's dependency resolver does not currently take into account…` is a notice
  that pip prints on *successful* installs, so it is excluded.

### 3.4 Side-field changes (decision 5)
- `edited_file`: only real edit commands (`edit`, `insert`, `append`, or anything whose
  output shows a `[File: …]` header) record a file. `rm reproduce.py` used to be recorded
  as editing whatever file was open.
- New per-step flags, stored in `runs.parquet`:
  - `no_match`: an inspect step whose output starts with `No matches found` (still an error).
  - `success_msg`: a test step without an error whose output claims success
    (`Script completed successfully, no errors.`, `all tests passed`, …). SWE-agent's
    own notice `Your command ran successfully and did not produce any output.` does not count.

### 3.5 Hand check
We read 150 random steps (command plus the start of the output) and judged each label:
**145 correct**. One real bug was found and fixed (the `goto` `Error:` case). One case is
debatable (`mprof` is memory_profiler's CLI, but the name doesn't match the repo, so it
stays "other"). Four had no output because the run was cut off, so they can't be judged
(labelled ok by default).

The 20-run sheet `docs/parser_validation.md` has been regenerated with the new parser for
teammates to check.

### 3.6 Tests
Every rule above has a case in `tests/test_parsing.py`; 71 tests in total. **Rule for the
future: every parser change gets a test.**

---

## 4. Effect

Shards 0–1, old → new (353k steps):

| Action | Old steps / err rate | New steps / err rate |
|---|---|---|
| inspect | 151,882 / 26.5% | 151,611 / 27.0% |
| edit | 128,419 / 33.1% | 128,267 / 35.0% |
| test | 50,767 / 58.3% | **55,928** / 64.0% |
| submit | 8,953 / 0% | 8,957 / 0% |
| other | 13,428 / 34.2% | **6,935** / 67.8% |
| idle | — | **1,751** / 22.9% |

"other" shrank by 48%. Most of the change went to test (repo CLI, chained runs) and the
new idle action. What's left in "other" now fails 68% of the time, because it's mostly
broken or off-task commands.

All 12 shards with the final parser (79,929 runs, 2.12M steps):

| Action | Steps | Error rate |
|---|---|---|
| inspect | 911,870 | 26.2% |
| edit | 767,639 | 36.6% |
| test | 333,568 | 66.0% |
| submit | 53,031 | 0% |
| other | 41,251 | 71.0% |
| idle | 8,158 | 11.2% |

---

## 5. Two design decisions, settled by experiment (`scripts/experiments/exp01_parser_decisions.py`)

The experiment uses **training splits only** (hmm_train + clf_train: 55,342 runs, 2,515
issues). val and test are untouched. Outputs are in `results/experiments/exp01_*.csv`.
For each question we looked at three kinds of evidence:
1. **behaviour:** what the agent does next;
2. **outcome:** how the event relates to failure, using logistic coefficients on counts in
   the first t steps, with 95% CIs from resampling whole issues;
3. **prediction:** 5-fold issue-grouped CV AUROC of the behaviour-feature logistic
   regression when only that choice changes.

### Decision 1: is "No matches found" an error? → **Yes (kept as `inspect+err`)**

What the agent does next:

| After… | next inspect | next edit | n |
|---|---|---|---|
| inspect ok | 0.769 | 0.203 | 453k |
| inspect real error | 0.963 | 0.012 | 88k |
| inspect **no match** | 0.957 | 0.026 | 72k |

Jensen-Shannon distance (0 = identical next-step patterns) from no-match: to real error
**0.056**, to ok **0.258**. The agent treats an empty search exactly like a failure: it
keeps searching instead of moving on to editing.

Link to failure (standardised coefficients, positive = more failure; t=10):
ok inspect +0.02 [−0.04, 0.07], real error +0.23 [0.17, 0.29], **no match +0.17 [0.08, 0.25]**.
This looks like an error, not like an ok step.

Prediction: err / ok / separate give AUROC 0.665 / 0.664 / 0.664 at t=10 (fold noise ±0.02),
so there is no difference.

→ Both interpretable signals say "error". It stays `inspect+err`, and we **don't** add a
separate HMM symbol (it would add parameters for no gain). The `no_match` flag is kept so
explanations can say *"searches that found nothing"* specifically.

### Decision 3: what does `any_test_passed` mean? → **suite passed OR success message ("msg")**

| Definition | Share of runs (t=10) | Success rate if true / false | Univariate AUROC |
|---|---|---|---|
| suite: pytest/unittest passed | 0.9% | 15.3% / 13.6% | 0.501 |
| **msg: suite OR script printed success** | 4.4% | **20.4% / 13.3%** | 0.513 |
| clean: any test step without an error | 34.9% | 16.0% / 12.3% | 0.536 (falls to 0.503 at t=20) |

Prediction: all three give the same CV AUROC to within 0.002, so the choice is about meaning.
- "suite" almost never fires: agents run their own reproduce scripts, not test suites.
- "clean" includes scripts that ran cleanly *before* any fix; it means "didn't crash",
  not "passed".
- "msg" means *"the agent saw evidence that its fix works"*, which is what an explanation
  needs. It also shows the largest success gap at t=10 and t=20. After a success message
  the agent usually edits next (72%, mostly cleaning up its reproduce script); after a
  suite pass it submits 30% of the time.

→ `features.py` now defines `any_test_passed = any(test_passed) or any(success_msg)`.

**Takeaway:** neither choice changes prediction, so both were decided on interpretability.
The raw flags (`no_match`, `success_msg`, `test_passed`) stay in `runs.parquet`, so these
choices are cheap to revisit.
