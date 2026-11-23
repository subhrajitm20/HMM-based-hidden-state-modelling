"""Step 5 (optional, for the text-based neural models): embed the text of every step.

For the first --max-steps steps of every run in runs.parquet, the command (first 200
characters) and the start of the environment's reply (first 300 characters) are embedded
with a small pretrained sentence encoder, then reduced with PCA to --dim numbers. The PCA
is fitted on training-split steps only. Names of the issue's owner and repository are
replaced by "repo" first, so the text doesn't simply give away which project it is.

Output: data/processed/step_text_emb.npz with
    run_id, offset, length   where each run's rows start and how many there are
    emb                      (total steps x dim) float16

    python scripts/05_embed_steps.py [--max-steps 30] [--dim 64] [--device mps]
"""
import argparse
import re
import time

import numpy as np
import pandas as pd
import pyarrow.parquet as pq
from sklearn.decomposition import PCA
from tqdm import tqdm

from hmm_agents.config import load_config
from hmm_agents.data import shard_index
from hmm_agents.parsing import step_texts
from hmm_agents.splits import TRAIN_SPLITS

ap = argparse.ArgumentParser()
ap.add_argument("--config", default=None)
ap.add_argument("--max-steps", type=int, default=30, help="longest prefix we ever predict at")
ap.add_argument("--dim", type=int, default=64)
ap.add_argument("--model", default="sentence-transformers/all-MiniLM-L6-v2")
ap.add_argument("--device", default="mps")
ap.add_argument("--batch-size", type=int, default=512)
args = ap.parse_args()
cfg = load_config(args.config)

runs = pd.read_parquet(cfg["paths"]["processed"] / "runs.parquet",
                       columns=["run_id", "instance_id", "n_steps", "split"])
wanted = dict(zip(runs["run_id"], runs["n_steps"]))
issue_of = dict(zip(runs["run_id"], runs["instance_id"]))
raw = sorted((cfg["paths"]["raw"] / "data").glob("train-*.parquet"))


def anonymise(text: str, instance_id: str) -> str:
    owner, rest = instance_id.split("__", 1) if "__" in instance_id else ("", instance_id)
    repo = re.sub(r"-\d+$", "", rest)
    for name in {owner, repo} - {""}:
        if len(name) >= 3:
            text = re.sub(re.escape(name), "repo", text, flags=re.IGNORECASE)
    return text


# 1. collect the step texts, in runs.parquet order
texts_of: dict[int, list[str]] = {}
for f in raw:
    pf = pq.ParquetFile(f)
    run_id = shard_index(f) * 100_000
    for batch in tqdm(pf.iter_batches(batch_size=500, columns=["trajectory"]), desc=f.name,
                      total=int(np.ceil(pf.metadata.num_rows / 500))):
        for r in batch.to_pylist():
            rid, run_id = run_id, run_id + 1
            if rid not in wanted:
                continue
            steps = step_texts(r["trajectory"] or [])
            if len(steps) != wanted[rid]:
                raise SystemExit(f"run {rid}: {len(steps)} texts but {wanted[rid]} parsed steps; "
                                 "is runs.parquet out of date?")
            texts_of[rid] = [anonymise(f"{cmd[:200]}\n{obs[:300]}", issue_of[rid])
                             for cmd, obs in steps[: args.max_steps]]

order = runs["run_id"].to_numpy()
lengths = np.array([len(texts_of[r]) for r in order])
offsets = np.concatenate([[0], np.cumsum(lengths)[:-1]])
all_texts = [t for r in order for t in texts_of[r]]
unique, inverse = np.unique(np.array(all_texts, dtype=object), return_inverse=True)
print(f"{len(all_texts):,} steps, {len(unique):,} distinct texts")

# 2. embed every distinct text once
from sentence_transformers import SentenceTransformer  # noqa: E402  (slow import)

encoder = SentenceTransformer(args.model, device=args.device)
start = time.time()
vectors = encoder.encode(list(unique), batch_size=args.batch_size, show_progress_bar=True,
                         normalize_embeddings=True, convert_to_numpy=True)
print(f"embedded in {time.time() - start:.0f} s")

# 3. PCA fitted on training steps only
is_train = np.repeat(runs["split"].isin(TRAIN_SPLITS).to_numpy(), lengths)
rng = np.random.default_rng(0)
train_rows = np.flatnonzero(is_train)
sample = rng.choice(train_rows, size=min(200_000, len(train_rows)), replace=False)
pca = PCA(n_components=args.dim, random_state=0).fit(vectors[inverse[sample]])
print(f"PCA keeps {pca.explained_variance_ratio_.sum():.1%} of the variance")
reduced = pca.transform(vectors).astype(np.float32)
reduced /= reduced[inverse[train_rows]].std(0)  # roughly unit scale, like the step encoding

out = cfg["paths"]["processed"] / "step_text_emb.npz"
np.savez(out, run_id=order, offset=offsets, length=lengths,
         emb=reduced[inverse].astype(np.float16))
print(f"saved {out}")
