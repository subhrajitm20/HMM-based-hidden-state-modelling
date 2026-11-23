"""Model registry: experiment configs refer to models by `type`."""
from __future__ import annotations

from typing import Callable

from .base import FailurePredictor, group_holdout, prefix_view
from .feature_lr import FeatureLR


def _seqnet(**kw):
    # imported lazily so the rest of the package works without torch installed
    from .neural import SequenceNet
    return SequenceNet(**kw)


REGISTRY: dict[str, Callable[..., FailurePredictor]] = {
    "feature_lr": FeatureLR,
    "seqnet": _seqnet,
}


def build_model(spec: dict, seed: int = 0) -> FailurePredictor:
    spec = dict(spec)
    kind = spec.pop("type")
    if kind not in REGISTRY:
        raise ValueError(f"unknown model type {kind!r}; known: {sorted(REGISTRY)}")
    return REGISTRY[kind](**spec, seed=seed)


__all__ = ["FailurePredictor", "group_holdout", "prefix_view", "build_model", "REGISTRY", "FeatureLR"]
