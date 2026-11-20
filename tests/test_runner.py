"""Model contract, prefix view, folds and the leakage check."""
import numpy as np
import pandas as pd
import pytest

from hmm_agents.features import clear_feature_cache
from hmm_agents.models import FailurePredictor, build_model, prefix_view
from hmm_agents.runner import check_prefix_invariance
from hmm_agents.splits import build_folds

rng = np.random.default_rng(0)
ACTS = ["inspect", "edit", "test", "submit", "other", "idle"]


def _runs(n=300):
    rows = []
    for i in range(n):
        L = int(rng.integers(4, 40))
        acts = rng.choice(ACTS, L)
        errs = rng.random(L) < (0.5 if i % 3 else 0.2)
        rows.append({
            "run_id": i, "instance_id": f"o__r-{i // 5}", "model_name": "m" + str(i % 2),
            "target": bool(i % 3 == 0), "exit_status": "x", "issue_len": 100 + i,
            "n_steps": L, "split": "clf_train" if i % 2 else "hmm_train",
            "symbols": [ACTS.index(a) * 2 + int(e) for a, e in zip(acts, errs)],
            "actions": list(acts), "errors": list(errs),
            "commands": [f"c{rng.integers(5)}" for _ in range(L)],
            "viewed_files": [""] * L, "edited_files": [""] * L,
            "test_passed": [False] * L, "no_match": [False] * L, "success_msg": [False] * L})
    return pd.DataFrame(rows)


def test_prefix_view_hides_future_and_outcome():
    r = _runs(20).assign(secret=1.0)
    pv = prefix_view(r, 3)
    assert not {"target", "exit_status", "n_steps", "split", "secret"} & set(pv.columns)
    assert all(len(s) == 3 for s in pv["symbols"]) and (pv["t"] == 3).all()


def test_feature_lr_fits_predicts_and_passes_leakage_check():
    clear_feature_cache()
    r = _runs()
    m = build_model({"name": "beh", "type": "feature_lr", "groups": ["behavior", "context"]})
    m.fit(r.drop(columns="target"), ~r.target.to_numpy(), [3, 5])
    p = m.predict_proba(prefix_view(r[r.n_steps > 3], 3), 3)
    assert p.shape == ((r.n_steps > 3).sum(),) and ((0 <= p) & (p <= 1)).all()
    check_prefix_invariance(m, r, 3)


def test_feature_lr_with_hmm(tmp_path, monkeypatch):
    clear_feature_cache()
    import hmm_agents.models.feature_lr as fl
    r = _runs(200)
    m = fl.FeatureLR("h", ["hmm", "hmm_hist", "behavior", "context"],
                     hmm={"K": 3, "n_init": 1, "n_iter": 5, "max_train_runs": None})
    monkeypatch.setattr(fl, "ROOT", tmp_path)
    m.fit(r.drop(columns="target"), ~r.target.to_numpy(), [5])
    from hmm_agents.features import BEHAVIOR_FEATURES
    assert len(m.columns()) == (3 + 1) + (3 * 3 + 2) + len(BEHAVIOR_FEATURES) + 1
    check_prefix_invariance(m, r, 5)
    assert list((tmp_path / "models" / "cache").glob("hmm_*.npz"))  # cached for reuse


class _Cheater(FailurePredictor):
    """Batch-dependent: standardises within the batch (like batch-norm left in train mode)."""
    name = "cheater"

    def fit(self, runs, y_fail, prefixes):
        return self

    def predict_proba(self, prefix_runs, t):
        x = np.array([sum(s) for s in prefix_runs["symbols"]], float)
        return 1 / (1 + np.exp(-(x - x.mean()) / (x.std() + 1e-9)))


def test_leakage_check_catches_batch_dependence():
    with pytest.raises(AssertionError, match="batch"):
        check_prefix_invariance(_Cheater(), _runs(), 5)


def test_folds_grouped_balanced_deterministic():
    tab = pd.DataFrame({"instance_id": [f"i{k}" for k in range(500)],
                        "split": ["hmm_train", "clf_train", "val", "test", "clf_train"] * 100,
                        "solve_rate": [(k % 7) / 7 for k in range(500)]})
    f1, f2 = build_folds(tab, 5, 0), build_folds(tab.sample(frac=1, random_state=3), 5, 0)
    pd.testing.assert_frame_equal(f1.reset_index(drop=True), f2.reset_index(drop=True))
    assert set(f1.instance_id) == set(tab[tab.split.isin(["hmm_train", "clf_train"])].instance_id)
    assert f1.fold.value_counts().max() - f1.fold.value_counts().min() <= 1


def test_ngram_features():
    from hmm_agents.features import ngram_features, ngram_names
    f = ngram_features([[0, 1, 1, 3]], 3)[0]  # prefix 0,1,1
    assert len(f) == len(ngram_names()) == 12 + 144
    assert f[0] == pytest.approx(1 / 3) and f[1] == pytest.approx(2 / 3)
    assert f[12 + 0 * 12 + 1] == 0.5 and f[12 + 1 * 12 + 1] == 0.5  # bigrams 0>1, 1>1
    clear_feature_cache()
    r = _runs()
    m = build_model({"name": "ng", "type": "feature_lr", "groups": ["ngram", "context"]})
    m.fit(r.drop(columns="target"), ~r.target.to_numpy(), [5])
    check_prefix_invariance(m, r, 5)
