"""Neural sequence models: they train, give probabilities, and only use steps up to t."""
import numpy as np
import pytest

pytest.importorskip("torch")

import hmm_agents.models.neural as nn_mod  # noqa: E402
from hmm_agents.models import build_model, prefix_view  # noqa: E402
from hmm_agents.runner import check_prefix_invariance  # noqa: E402
from test_runner import _runs  # noqa: E402

FAST = {"hidden": 8, "max_epochs": 2, "patience": 1, "batch_size": 64}


@pytest.mark.parametrize("arch,extra", [
    ("cnn", {"layers": 2, "kernel": 3}),
    ("gru", {}),
    ("transformer", {"layers": 1, "heads": 2, "pretrain_epochs": 1}),
])
def test_sequence_nets_fit_predict_and_are_causal(arch, extra):
    r = _runs(200)
    m = build_model({"name": arch, "type": "seqnet", "arch": arch, **FAST, **extra})
    assert m.stochastic
    m.fit(r.drop(columns="target"), ~r.target.to_numpy(), [3, 5])
    p = m.predict_proba(prefix_view(r[r.n_steps > 5], 5), 5)
    assert p.shape == ((r.n_steps > 5).sum(),) and ((p > 0) & (p < 1)).all()
    for t in (3, 5):
        check_prefix_invariance(m, r, t)
    if arch == "transformer":
        assert np.isfinite(m.pretrain_loss_)


def test_same_seed_same_model():
    r = _runs(150)
    preds = []
    for _ in range(2):
        m = build_model({"name": "g", "type": "seqnet", "arch": "gru", **FAST}, seed=3)
        m.fit(r.drop(columns="target"), ~r.target.to_numpy(), [3, 5])
        preds.append(m.predict_proba(prefix_view(r[r.n_steps > 3], 3), 3))
    assert np.allclose(preds[0], preds[1])


def test_text_embeddings_are_cut_to_the_prefix(tmp_path, monkeypatch):
    r = _runs(120)
    L = np.minimum(r.n_steps.to_numpy(), 5)
    rng = np.random.default_rng(0)
    np.savez(tmp_path / "emb.npz", run_id=r.run_id.to_numpy(),
             offset=np.concatenate([[0], np.cumsum(L)[:-1]]), length=L,
             emb=rng.normal(size=(L.sum(), 4)).astype(np.float16))
    monkeypatch.setattr(nn_mod, "ROOT", tmp_path)
    m = build_model({"name": "gt", "type": "seqnet", "arch": "gru", "text": True,
                     "text_file": "emb.npz", **FAST})
    m.fit(r.drop(columns="target"), ~r.target.to_numpy(), [3, 5])
    seqs = m._sequences(prefix_view(r[r.n_steps > 3], 3), 3)
    assert all(s.shape == (3, nn_mod.STEP_DIM + 4) for s in seqs)
    check_prefix_invariance(m, r, 3)
