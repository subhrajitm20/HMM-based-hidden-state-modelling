"""Turn a raw SWE-agent trajectory into a sequence of discrete steps.

Raw format (nebius/SWE-agent-trajectories): `trajectory` is a list of messages
    {"role": "system" | "user" | "ai", "text": str, ...}
msg 0 = system prompt, msg 1 = issue + instructions, then alternating
ai (thought + one fenced command) / user (environment observation).

One *step* = one ai message paired with the observation that follows it.
Each step gets an ACTION (what kind of command) and an ERROR flag (did the
observation show a failure). The observation symbol is ACTION+ok / ACTION+err.

THIS FILE IS THE MAIN THING TO VALIDATE BY HAND (see notebooks/ and docs/).
Rules are deliberately simple and easy to edit.
"""
from __future__ import annotations

import re
import shlex
from dataclasses import dataclass

# ---------------------------------------------------------------- vocabulary
ACTIONS = ["inspect", "edit", "test", "submit", "other"]
SYMBOLS = [f"{a}+{e}" for a in ACTIONS for e in ("ok", "err")]
SYMBOL_TO_ID = {s: i for i, s in enumerate(SYMBOLS)}

# First token of the command -> action. Anything not listed -> "other".
ACTION_RULES: dict[str, str] = {
    # inspect / search / navigate (SWE-agent interface + shell)
    **{c: "inspect" for c in [
        "open", "goto", "scroll_up", "scroll_down", "find_file", "search_dir",
        "search_file", "ls", "cd", "pwd", "cat", "head", "tail", "less", "more",
        "grep", "egrep", "rg", "find", "tree", "wc", "diff", "file", "which",
        "search", "search_github", "next_match", "prev_match"]},
    # edit / create / modify files
    **{c: "edit" for c in [
        "edit", "create", "insert", "append", "rm", "mv", "cp", "touch", "mkdir",
        "patch", "str_replace", "apply_patch"]},
    # run / test / execute
    **{c: "test" for c in [
        "python", "python3", "pytest", "py.test", "tox", "nosetests", "make",
        "pip", "pip3", "bash", "sh", "node", "npm", "yarn", "go", "cargo",
        "java", "javac", "mvn", "gradle", "ruby", "rake", "php", "./",
        # linters / type checkers / benchmark & test runners
        "mypy", "flake8", "pyflakes", "pylint", "ruff", "black", "isort",
        "pyupgrade", "nose2", "coverage", "asv", "unittest"]},
    "submit": "submit",
}

# Observation patterns that mean "this step failed". Checked per action, because
# e.g. `open foo.py` legitimately displays code containing "Error" / "raise".
_RUNTIME_ERR = re.compile(
    r"Traceback \(most recent call last\)|^\s*\w*(Error|Exception)\b[:\s]|"
    r"\bFAILED\b|\b\d+ failed\b|command not found|No such file or directory|"
    r"Segmentation fault|SyntaxError|exit code [1-9]",
    re.MULTILINE)
_EDIT_ERR = re.compile(
    r"Your proposed edit has introduced new syntax error|E999|"
    r"Error: |No file open|Usage: edit|already exists|No such file", re.IGNORECASE)
_INTERFACE_ERR = re.compile(
    r"not found|No such file or directory|Usage: |No matches found|"
    r"does not exist|must be a|Invalid|command not found", re.IGNORECASE)
_TEST_PASSED = re.compile(r"\b\d+ passed\b|^OK\b|Ran \d+ tests?.*\n+OK", re.MULTILINE)

_LEADING_WORD = re.compile(r"[A-Za-z_]+[0-9]*")
_FENCE = re.compile(r"```[^\n]*\n(.*?)```", re.DOTALL)
_OPEN_FILE = re.compile(r"\(Open file: ([^)\n]+)\)")
_FILE_HEADER = re.compile(r"\[File: ([^\s\]]+)")


@dataclass
class Step:
    action: str
    error: bool
    command: str          # normalized first line of the command
    viewed_file: str | None
    edited_file: str | None
    test_passed: bool

    @property
    def symbol(self) -> int:
        return SYMBOL_TO_ID[f"{self.action}+{'err' if self.error else 'ok'}"]


def extract_command(ai_text: str) -> str:
    """Return the command the agent issued: the content of the last fenced block."""
    blocks = _FENCE.findall(ai_text or "")
    return blocks[-1].strip() if blocks else ""


def classify_action(command: str) -> str:
    if not command:
        return "other"
    first_line = command.splitlines()[0].strip()
    if first_line.startswith("./"):
        return "test"
    try:
        tokens = shlex.split(first_line, posix=True)
    except ValueError:
        tokens = first_line.split()
    if not tokens:
        return "other"
    head = tokens[0]
    # `sed -i` and shell redirection into a file are edits
    if head == "sed" and "-i" in tokens:
        return "edit"
    if head in ("echo", "printf", "cat") and (">" in first_line):
        return "edit"
    if head == "git":
        sub = tokens[1] if len(tokens) > 1 else ""
        return "edit" if sub in ("apply", "checkout", "restore", "stash", "reset") else "inspect"
    if head in ACTION_RULES:
        return ACTION_RULES[head]
    # Agents often glue punctuation to the command: `find.`, `cd..`, `ls.github`
    m = _LEADING_WORD.match(head)
    return ACTION_RULES.get(m.group(0), "other") if m else "other"


def is_error(action: str, observation: str) -> bool:
    obs = observation or ""
    if action == "test":
        return bool(_RUNTIME_ERR.search(obs))
    # For edit/inspect only look at the first lines: interface errors are short
    # messages at the top, whereas the echoed file contents can contain anything.
    head = "\n".join(obs.splitlines()[:3])
    if action == "edit":
        return bool(_EDIT_ERR.search(head))
    if action == "inspect":
        return bool(_INTERFACE_ERR.search(head))
    if action == "other":
        return bool(_RUNTIME_ERR.search(obs)) or bool(_INTERFACE_ERR.search(obs[:300]))
    return False  # submit


def _normalize(command: str) -> str:
    return " ".join(command.splitlines()[0].split()) if command else ""


def parse_trajectory(trajectory: list[dict]) -> tuple[list[Step], str]:
    """Return (steps, issue_text)."""
    msgs = [m for m in trajectory if m.get("role") in ("user", "ai")]
    issue = ""
    if msgs and msgs[0]["role"] == "user":
        text = msgs[0].get("text") or ""
        m = re.search(r"ISSUE:\n(.*?)(?:\nINSTRUCTIONS:|\Z)", text, re.DOTALL)
        issue = m.group(1) if m else text

    steps: list[Step] = []
    open_file: str | None = None
    for i, m in enumerate(msgs):
        if m["role"] != "ai":
            continue
        has_obs = i + 1 < len(msgs) and msgs[i + 1]["role"] == "user"
        obs = (msgs[i + 1].get("text") or "") if has_obs else ""
        command = extract_command(m.get("text") or "")
        action = classify_action(command)
        err = is_error(action, obs)

        header = _FILE_HEADER.search(obs)
        viewed = header.group(1) if (header and action == "inspect") else None
        edited = None
        if action == "edit" and not err:
            edited = header.group(1) if header else open_file
        of = _OPEN_FILE.search(obs)
        if of and of.group(1).strip() != "n/a":
            open_file = of.group(1).strip()

        steps.append(Step(
            action=action, error=err, command=_normalize(command),
            viewed_file=viewed, edited_file=edited,
            test_passed=(action == "test" and not err and bool(_TEST_PASSED.search(obs))),
        ))
    return steps, issue
