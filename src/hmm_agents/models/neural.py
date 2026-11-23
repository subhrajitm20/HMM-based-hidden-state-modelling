"""Neural sequence models: a causal CNN, a GRU and a small Transformer.

All three read a run one step at a time and give P(fail) at every step, using only the
steps up to that point, so one network covers every prefix length t. Each step is the
19-number encoding from encoding.py, optionally followed by a text embedding of the
step's command and output (scripts/05_embed_steps.py). The log of the issue length is
added just before the output layer.

Training uses binary cross-entropy at every step t from min(prefixes) to max(prefixes)
where the run is still going (n_steps > t), with early stopping on 10% of the training
issues held out. The Transformer can first be pretrained without labels to predict the
next step's symbol, the same way the HMM learns from unlabelled runs.

The acting model's name is not used at all.
"""
from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import torch
from torch import nn

from ..config import ROOT
from ..encoding import D as STEP_DIM
from ..encoding import encode_run
from ..parsing import SYMBOLS
from .base import FailurePredictor, group_holdout

TEXT_FILE = "data/processed/step_text_emb.npz"
_TEXT_CACHE: dict[str, tuple[dict[int, tuple[int, int]], np.ndarray]] = {}


def load_text_embeddings(path: str | Path) -> tuple[dict[int, tuple[int, int]], np.ndarray]:
    """run_id -> (offset, length) into one big (steps x dim) array. Loaded once per path."""
    key = str(path)
    if key not in _TEXT_CACHE:
        d = np.load(path)
        index = {int(r): (int(o), int(n)) for r, o, n in zip(d["run_id"], d["offset"], d["length"])}
        _TEXT_CACHE[key] = (index, d["emb"])
    return _TEXT_CACHE[key]


# ------------------------------------------------------------------------ networks

class CausalCNN(nn.Module):
    """Stacked 1D convolutions that only look back (left padding), followed by a running
    mean and running max over the steps so far."""

    def __init__(self, d_in: int, hidden: int, layers: int, kernel: int, dropout: float):
        super().__init__()
        self.kernel = kernel
        self.convs = nn.ModuleList(
            nn.Conv1d(d_in if i == 0 else hidden, hidden, kernel) for i in range(layers))
        self.drop = nn.Dropout(dropout)
        self.out_dim = 3 * hidden

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        h = x.transpose(1, 2)
        for conv in self.convs:
            h = self.drop(torch.relu(conv(nn.functional.pad(h, (self.kernel - 1, 0)))))
        h = h.transpose(1, 2)
        steps = torch.arange(1, h.shape[1] + 1, device=h.device, dtype=h.dtype)[None, :, None]
        return torch.cat([h, h.cumsum(1) / steps, torch.cummax(h, 1).values], -1)


class GRUBody(nn.Module):
    def __init__(self, d_in: int, hidden: int, layers: int, dropout: float):
        super().__init__()
        self.gru = nn.GRU(d_in, hidden, layers, batch_first=True,
                          dropout=dropout if layers > 1 else 0.0)
        self.drop = nn.Dropout(dropout)
        self.out_dim = hidden

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        return self.drop(self.gru(x)[0])


class TransformerBody(nn.Module):
    """A small decoder-style Transformer: each step attends only to itself and earlier
    steps. Learned position embeddings, pre-layer-norm."""

    def __init__(self, d_in: int, hidden: int, layers: int, heads: int, dropout: float,
                 max_len: int):
        super().__init__()
        self.inp = nn.Linear(d_in, hidden)
        self.pos = nn.Embedding(max_len, hidden)
        layer = nn.TransformerEncoderLayer(hidden, heads, 2 * hidden, dropout,
                                           batch_first=True, norm_first=True)
        self.enc = nn.TransformerEncoder(layer, layers, enable_nested_tensor=False)
        self.norm = nn.LayerNorm(hidden)
        self.out_dim = hidden

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        T = x.shape[1]
        h = self.inp(x) + self.pos(torch.arange(T, device=x.device))[None]
        mask = nn.Transformer.generate_square_subsequent_mask(T, device=x.device, dtype=h.dtype)
        return self.norm(self.enc(h, mask=mask, is_causal=True))


class SequenceClassifier(nn.Module):
    """Body + a failure head (with the issue length) + a next-symbol head for pretraining."""

    def __init__(self, body: nn.Module):
        super().__init__()
        self.body = body
        self.fail_head = nn.Linear(body.out_dim + 1, 1)
        self.next_head = nn.Linear(body.out_dim, len(SYMBOLS))

    def forward(self, x: torch.Tensor, issue: torch.Tensor) -> tuple[torch.Tensor, torch.Tensor]:
        h = self.body(x)
        extra = issue[:, None, None].expand(-1, h.shape[1], 1)
        return self.fail_head(torch.cat([h, extra], -1)).squeeze(-1), self.next_head(h)


# ---------------------------------------------------------------------- predictor

class SequenceNet(FailurePredictor):
    stochastic = True

    def __init__(self, name: str, arch: str = "gru", hidden: int = 64, layers: int = 1,
                 kernel: int = 3, heads: int = 4, dropout: float = 0.1, text: bool = False,
                 text_file: str = TEXT_FILE, pretrain_epochs: int = 0, lr: float = 1e-3,
                 weight_decay: float = 1e-4, batch_size: int = 256, max_epochs: int = 30,
                 patience: int = 3, holdout_frac: float = 0.1, threads: int | None = None,
                 seed: int = 0):
        if arch not in ("cnn", "gru", "transformer"):
            raise ValueError(f"arch must be cnn, gru or transformer, got {arch!r}")
        self.name, self.arch, self.seed = name, arch, seed
        self.hidden, self.layers, self.kernel, self.heads = hidden, layers, kernel, heads
        self.dropout, self.text, self.text_file = dropout, text, text_file
        self.pretrain_epochs, self.lr, self.weight_decay = pretrain_epochs, lr, weight_decay
        self.batch_size, self.max_epochs, self.patience = batch_size, max_epochs, patience
        self.holdout_frac, self.threads = holdout_frac, threads

    # -- inputs
    def _text(self):
        return load_text_embeddings(ROOT / self.text_file) if self.text else None

    def _sequences(self, runs: pd.DataFrame, max_len: int) -> list[np.ndarray]:
        """Per run: (T x D) inputs for its first min(length, max_len) steps."""
        text = self._text()
        out = []
        for row in runs.to_dict("records"):
            x = encode_run(row, max_len)
            if text is not None:
                off, n = text[0][int(row["run_id"])]
                emb = text[1][off: off + min(n, len(x))].astype(np.float32)
                if len(emb) < len(x):  # only possible if the text file is out of date
                    raise ValueError(f"run {row['run_id']}: text embeddings are too short")
                x = np.hstack([x, emb])
            out.append(x)
        return out

    @staticmethod
    def _pad(seqs: list[np.ndarray]) -> tuple[np.ndarray, np.ndarray]:
        lengths = np.array([len(s) for s in seqs])
        X = np.zeros((len(seqs), lengths.max(), seqs[0].shape[1]), np.float32)
        for i, s in enumerate(seqs):
            X[i, : len(s)] = s
        return X, lengths

    def _issue(self, runs: pd.DataFrame) -> np.ndarray:
        return ((np.log1p(runs["issue_len"].to_numpy(float)) - self.issue_mu_) / self.issue_sd_)

    def _build(self, d_in: int) -> SequenceClassifier:
        if self.arch == "cnn":
            body = CausalCNN(d_in, self.hidden, self.layers, self.kernel, self.dropout)
        elif self.arch == "gru":
            body = GRUBody(d_in, self.hidden, self.layers, self.dropout)
        else:
            body = TransformerBody(d_in, self.hidden, self.layers, self.heads, self.dropout,
                                   self.max_len_)
        return SequenceClassifier(body)

    # -- training
    def _epochs(self, net, X, issue, target, mask, fit_idx, hold_idx, loss_fn, lr):
        """Train until the held-out loss stops improving; keep the best weights."""
        opt = torch.optim.AdamW(net.parameters(), lr=lr, weight_decay=self.weight_decay)
        gen = torch.Generator().manual_seed(self.seed)
        best, best_state, bad = np.inf, copy.deepcopy(net.state_dict()), 0
        for _ in range(self.max_epochs):
            net.train()
            order = fit_idx[torch.randperm(len(fit_idx), generator=gen).numpy()]
            for start in range(0, len(order), self.batch_size):
                b = order[start: start + self.batch_size]
                loss = loss_fn(net, X[b], issue[b], target[b], mask[b])
                opt.zero_grad()
                loss.backward()
                nn.utils.clip_grad_norm_(net.parameters(), 1.0)
                opt.step()
            net.eval()
            with torch.no_grad():
                held = float(loss_fn(net, X[hold_idx], issue[hold_idx], target[hold_idx],
                                     mask[hold_idx]))
            if held < best - 1e-4:
                best, best_state, bad = held, copy.deepcopy(net.state_dict()), 0
            else:
                bad += 1
                if bad >= self.patience:
                    break
        net.load_state_dict(best_state)
        return best

    @staticmethod
    def _fail_loss(net, x, issue, y, mask):
        logits = net(x, issue)[0]
        loss = nn.functional.binary_cross_entropy_with_logits(logits, y, reduction="none")
        return (loss * mask).sum() / mask.sum().clamp(min=1)

    @staticmethod
    def _next_loss(net, x, issue, nxt, mask):
        logits = net(x, issue)[1]
        loss = nn.functional.cross_entropy(logits.transpose(1, 2), nxt, reduction="none")
        return (loss * mask).sum() / mask.sum().clamp(min=1)

    def fit(self, runs, y_fail, prefixes):
        if self.threads:
            torch.set_num_threads(self.threads)
        torch.manual_seed(self.seed)
        np.random.seed(self.seed)
        self.max_len_ = max(prefixes)
        t_lo = min(prefixes)
        runs = runs.reset_index(drop=True)
        log_len = np.log1p(runs["issue_len"].to_numpy(float))
        self.issue_mu_, self.issue_sd_ = log_len.mean(), log_len.std() or 1.0

        Xn, lengths = self._pad(self._sequences(runs, self.max_len_))
        X = torch.from_numpy(Xn)
        issue = torch.from_numpy(self._issue(runs).astype(np.float32))
        T = X.shape[1]
        steps = np.arange(1, T + 1)
        n_steps = runs["n_steps"].to_numpy()
        # failure loss at step t (position t-1) for t_lo <= t, while the run is still going
        fail_mask = torch.from_numpy(((steps[None] >= t_lo) & (steps[None] < n_steps[:, None])
                                      & (steps[None] <= lengths[:, None])).astype(np.float32))
        y = torch.from_numpy(np.repeat(np.asarray(y_fail, np.float32)[:, None], T, 1))

        fit_mask, hold_mask = group_holdout(runs, self.holdout_frac, self.seed)
        fit_idx, hold_idx = np.flatnonzero(fit_mask), np.flatnonzero(hold_mask)
        net = self._build(X.shape[2])

        if self.pretrain_epochs:
            sym = np.zeros((len(runs), T), np.int64)
            for i, s in enumerate(runs["symbols"]):
                s = np.asarray(s[:T])
                sym[i, : len(s) - 1] = s[1:]  # position p predicts the symbol at p + 1
            next_mask = torch.from_numpy((steps[None] < lengths[:, None]).astype(np.float32))
            keep = self.max_epochs
            self.max_epochs = self.pretrain_epochs
            self.pretrain_loss_ = self._epochs(net, X, issue, torch.from_numpy(sym), next_mask,
                                               fit_idx, hold_idx, self._next_loss, self.lr)
            self.max_epochs = keep

        self.holdout_loss_ = self._epochs(net, X, issue, y, fail_mask, fit_idx, hold_idx,
                                          self._fail_loss, self.lr / 2 if self.pretrain_epochs
                                          else self.lr)
        # predict in double precision, so a run's score doesn't depend on what else is in
        # the batch (float32 sums can differ in the last digits between batch sizes)
        self.net_ = net.double().eval()
        return self

    def predict_proba(self, prefix_runs, t):
        prefix_runs = prefix_runs.reset_index(drop=True)
        out = np.empty(len(prefix_runs))
        for start in range(0, len(prefix_runs), 4096):
            part = prefix_runs.iloc[start: start + 4096]
            Xn, lengths = self._pad(self._sequences(part, min(t, self.max_len_)))
            with torch.no_grad():
                logits = self.net_(torch.from_numpy(Xn).double(),
                                   torch.from_numpy(self._issue(part)))[0].numpy()
            out[start: start + len(part)] = logits[np.arange(len(part)), lengths - 1]
        return 1.0 / (1.0 + np.exp(-out))

    def get_config(self) -> dict[str, Any]:
        return {"name": self.name, "type": "seqnet", "arch": self.arch, "hidden": self.hidden,
                "layers": self.layers, "kernel": self.kernel, "heads": self.heads,
                "dropout": self.dropout, "text": self.text, "pretrain_epochs": self.pretrain_epochs,
                "lr": self.lr, "weight_decay": self.weight_decay, "batch_size": self.batch_size,
                "max_epochs": self.max_epochs, "patience": self.patience,
                "holdout_frac": self.holdout_frac, "seed": self.seed,
                "step_dim": STEP_DIM, "holdout_loss": getattr(self, "holdout_loss_", None)}
