"""Run an experiment under the evaluation protocol (docs/PROTOCOL.md).

    python scripts/run_experiment.py configs/experiments/<name>.yaml --mode cv
    python scripts/run_experiment.py configs/experiments/<name>.yaml --mode val
    python scripts/run_experiment.py configs/experiments/<name>.yaml --mode test --final

Develop with --mode cv. Use --mode val only to confirm a finished, pre-declared claim
(it is logged in logs/val_runs.log). Outputs: results/<name>/<mode>/.
"""
import argparse

import yaml

from hmm_agents.config import load_config
from hmm_agents.runner import MODES, run_experiment

ap = argparse.ArgumentParser()
ap.add_argument("experiment")
ap.add_argument("--mode", required=True, choices=MODES)
ap.add_argument("--final", action="store_true")
ap.add_argument("--config", default=None)
ap.add_argument("--n-boot", type=int, default=None, help="override eval.n_boot (quick checks)")
args = ap.parse_args()

with open(args.experiment, encoding="utf-8") as f:
    exp = yaml.safe_load(f)
out = run_experiment(exp, load_config(args.config), args.mode, final=args.final,
                     n_boot=args.n_boot)
print(f"\nWrote {out}/")
