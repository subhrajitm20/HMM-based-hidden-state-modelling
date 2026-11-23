# Parser decisions

How a raw step becomes a symbol is a set of hand-written rules in
`src/hmm_agents/parsing.py`. This file records every rule change made after
manual validation: what was found, what was decided, and why. Each decision has
a test in `tests/test_parsing.py`.

## Round 1 (2026-11-21)

Sheet: `docs/parser_validation_round1.md` (20 runs from shard 0, seed 0, with
hand marks). Before/after effect measured on the first 3,000 runs of shard 0
(81,088 steps): 2,227 steps (2.75%) changed symbol.

### Rule changes

| # | Found in | Change | Steps changed |
|---|---|---|---|
| 1 | pypistats run, steps 0 and 3 | Running the repository's own program (first word matches the repo name in `instance_id`, e.g. `pypistats` in `hugovk__pypistats-41`) is `test`, not `other` | 599 |
| 2 | beniget run, step 5 | `EXECUTION TIMED OUT` is an error for every action except submit | 527 |
| 3 | pymdown run, step 1 | Chained commands (`a && b`, `a; b`, `a \| b`) take the action of their most active part: submit > test > edit > inspect > other. Splitting respects quotes | 94 |
| 4 | pymdown run, step 0 | `File exists` is an edit error | 10 |
| 5 | pymdown run, steps 6, 7, 13, 14 | `markdown`, `pandoc` are `test` (they print a rendered file); `chrome`, `firefox`, `xdg-open` are `inspect` | 5 |
| 6 | before/after check | Shell-level failures (`/bin/bash: line N: …`, `syntax error near unexpected token`, `unexpected EOF while looking for matching`) are errors for every action except submit | 751 |
| 7 | before/after check | A `usage:` message from `test`/`other` is an error (wrong arguments) unless the command asked for help (`-h`, `--help`, `help`) | 91 |
| 8 | before/after check | Capitalised `ERROR` at the start of a line is a runtime error, except pip's harmless "dependency resolver" notice | 288 |
| 9 | before/after check | Terminal colour codes (`\x1b[31m…`) are stripped from the output before any error check | (part of 8) |

Counts are on the 81,088-step sample. Each changed step is counted once, under
the first rule that explains it. 16 steps lost their error flag; 13 are
requested `--help` output that the old `Usage:` rule wrongly flagged.

Rules 6–9 were not marked by hand. They surfaced when checking the effect of
rules 1–5: moving repo programs from `other` to `test` lost the `Usage:` check
that `other` had, and the samples showed shell errors, `ERROR:` lines and
coloured output that no rule caught.

### Known limitation

A script that runs to completion is `ok` even if a command inside it failed,
for example `./build.sh` whose inner `grep` printed `unrecognized option`, or
`./reproduce.sh` printing `mount point does not exist`. The output gives no exit
code, so a failure inside the script can't be told apart reliably from a message
the script prints on purpose.

### Decisions where a mark was not adopted

- **dvc run, step 4** (`python reproduce_bug.py` → `Branch not found: …`):
  stays `test+ok`. The script ran to completion and printed a message the
  agent's own code writes. The error flag means "the command broke" (crash,
  failing tests, missing file, shell rejection), not "the result was
  unwelcome". Matching every "not found" in program output would also flag
  normal output.
- **markdown / pandoc**: marked as `edit`, adopted as `test`. They print the
  converted file to the screen and don't write a file unless given `-o` or a
  redirect.
- **pypistats**: marked as `inspect`, adopted as `test`. Running the project's
  program to see its behaviour is the same kind of step as `python reproduce.py`.

## Round 2 (2026-11-21)

Sheet: `docs/parser_validation.md` (20 different runs from shard 0, seed 1, 427
steps), labelled with the round-1 rules. Reviewed by hand and judged almost
entirely correct; no rows were marked, so no rule changes. An exact error count
for the report is still to be recorded.

### Standing definitions

- **action** = what kind of command was issued (`inspect` look, `edit` change
  files, `test` run code, `submit` finish, `other` unrecognised).
- **error** = the command itself failed. An edit that applies but doesn't fix
  the bug is `ok`. An empty search (`No matches found`) counts as an error.
