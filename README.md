# CSE 250A Final Project

## Setup

```sh
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt && pip install -e .

python scripts/01_download.py --all
python scripts/00_make_splits.py
python scripts/00b_make_folds.py
python scripts/02_preprocess.py
```

## Run

```sh
# Cross-validation experiments
for exp in confirm_trap_features diag_hmm_vs_ngram hmm_full_data zoo_classifiers \
           zoo_hmm_family hsmm_capacity k14_check zoo_neural zoo_cnn; do
  python scripts/run_experiment.py configs/experiments/$exp.yaml --mode cv
done

# Final comparison (validation, then test)
python scripts/run_experiment.py configs/experiments/final_comparison.yaml --mode val
python scripts/run_experiment.py configs/experiments/final_comparison.yaml --mode test --final

# Latent-state explanations
for s in 0 1 2; do python scripts/experiments/exp02_model_explanations.py --seed $s; done
python scripts/experiments/exp02b_stability.py
```

Results are written to `results/<experiment>/<mode>/`. To print a summary:

```sh
python scripts/summarize.py results/<experiment>/<mode>
```

## Independent pipeline

```sh
cd archive/parallel_dev
export PYTHONPATH=src
python scripts/01_download.py --all
python scripts/02_preprocess.py
python scripts/03_train_hmm.py
python scripts/05_early_prediction.py
python scripts/07_within_issue.py
```