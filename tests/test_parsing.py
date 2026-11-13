"""Parser tests. Add a case here every time manual validation finds a mistake."""
import pandas as pd
import pytest

from hmm_agents.parsing import classify_action, extract_command, is_error, parse_trajectory
from hmm_agents.splits import make_splits


@pytest.mark.parametrize("cmd,action", [
    ("open lexicon/providers/memset.py 144", "inspect"),
    ('find_file "memset.py" lexicon', "inspect"),
    ("search_dir \"raise_for_status\"", "inspect"),
    ("scroll_down", "inspect"),
    ("ls -F", "inspect"),
    ("edit 138:138\n        r = requests.request(...)\nend_of_edit", "edit"),
    ("create reproduce.py", "edit"),
    ("sed -i 's/a/b/' foo.py", "edit"),
    ("python reproduce.py", "test"),
    ("pytest tests/test_x.py -k foo", "test"),
    ("submit", "submit"),
    ("find. -name '*.py'", "inspect"),
    ("cd..", "inspect"),
    ("mypy src/", "test"),
    ("lexicon memset create example.com TXT --name x", "other"),
    ("", "other"),
])
def test_classify_action(cmd, action):
    assert classify_action(cmd) == action


def test_extract_command_takes_last_fenced_block():
    text = "Thought...\n```\nls\n```\nActually:\n```\nopen a.py\n```"
    assert extract_command(text) == "open a.py"
    assert extract_command("no command here") == ""


def test_error_detection_is_action_aware():
    code_listing = "[File: /x/a.py (10 lines total)]\n1: raise ValueError('bad')\n"
    assert not is_error("inspect", code_listing)
    assert is_error("test", "Traceback (most recent call last):\n  File ...\nValueError: x")
    assert is_error("edit", "Your proposed edit has introduced new syntax error(s).")
    assert is_error("inspect", "Directory src not found\n\n(Open file: n/a)")
    assert not is_error("test", "All good\n3 passed in 0.1s")
    edit_ok = "[File: /r/a.py (40 lines total)]\n1: import x\n2: x = 1\n3: y = 2\n4: print('Error: bad')"
    assert not is_error("edit", edit_ok)


def test_parse_trajectory_pairs_actions_with_observations():
    traj = [
        {"role": "system", "text": None},
        {"role": "user", "text": "ISSUE:\nIt breaks\nINSTRUCTIONS:\n..."},
        {"role": "ai", "text": "```\nopen a.py\n```"},
        {"role": "user", "text": "[File: /r/a.py (5 lines total)]\n(Open file: /r/a.py)"},
        {"role": "ai", "text": "```\nedit 1:1\nx = 1\nend_of_edit\n```"},
        {"role": "user", "text": "[File: /r/a.py (5 lines total)]\nFile updated."},
        {"role": "ai", "text": "```\npython a.py\n```"},
        {"role": "user", "text": "Traceback (most recent call last):\nNameError: y"},
        {"role": "ai", "text": "```\nsubmit\n```"},
    ]
    steps, issue = parse_trajectory(traj)
    assert issue == "It breaks"
    assert [s.action for s in steps] == ["inspect", "edit", "test", "submit"]
    assert [s.error for s in steps] == [False, False, True, False]
    assert steps[0].viewed_file == "/r/a.py" and steps[1].edited_file == "/r/a.py"


def test_splits_keep_instances_together():
    df = pd.DataFrame({"instance_id": [f"i{k // 3}" for k in range(300)],
                       "target": [k % 4 == 0 for k in range(300)]})
    df["split"] = make_splits(df, test=0.15, val=0.15, hmm_frac_of_train=0.5, seed=0).values
    assert df.groupby("instance_id")["split"].nunique().max() == 1
    assert set(df.split) == {"hmm_train", "clf_train", "val", "test"}
