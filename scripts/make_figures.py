"""Make figures and tables for the report from saved results.

    .venv/bin/python scripts/make_figures.py                  # the plots listed under `make:`
    .venv/bin/python scripts/make_figures.py --list           # every available plot
    .venv/bin/python scripts/make_figures.py --only fig2 tradeoff
    .venv/bin/python scripts/make_figures.py --all            # every plot whose inputs exist
    .venv/bin/python scripts/make_figures.py --replot         # restyle only, from saved CSVs
    .venv/bin/python scripts/make_figures.py --recompute      # redo the numbers

What goes in each plot (models, labels, state names, ...) is set in configs/figures.yaml.
Slow numbers (bootstrap, Viterbi) are saved as CSV in <out_dir>/data/ and reused, so
restyling is fast; they are recomputed when missing, with --recompute, or (paired
differences) when the predictions or the model list changed.

FINALIZED for the report (agreed 2026-11-23; 7-page limit, so only these go in the paper):
    fig1    (a) learned HMM modes as a graph, coloured by success rate if entered;
            (b) one failing run: its symbols and the forward-filtered mode probabilities
    fig2    paired AUROC difference vs prefix length t, with issue-bootstrap 95% CIs
    fig3    every model vs one baseline at t_primary, pooled and within issue
    table1  AUROC (pooled and within issue) at a few t, as a LaTeX table

OPTIONAL (exploration, appendix or slides; not in the paper unless we decide otherwise):
    auroc_vs_t         raw AUROC vs t per model, with CI bands
    pooled_vs_within   pooled vs within-issue AUROC at t_primary, plus the oracle
    tradeoff           stop the riskiest q% at t: successes lost and compute saved
    trap_bars          success rate if entered, per state, vs the base rate
    occupancy          share of steps in each state, successful vs failing runs
    emissions          emission matrix heatmap P(symbol | state)
    transitions        transition matrix heatmap
    run_lengths        run length histogram, solved vs failed (train runs)
    issue_solve_rates  histogram of per-issue solve rates (why within-issue AUROC matters)
    coefficients       largest logistic-regression weights of one model at one t
    transition_contrast  log A_fail / A_success of the class-conditional HMM (exp02)
    dwell              P(stay >= 10 steps): geometric HMM vs explicit-duration HMM (exp02)

Inputs: results/<exp>/<mode>/{predictions.parquet, metrics.csv, tradeoff.csv,
coefficients.csv} from run_experiment.py; data/processed/runs.parquet and the cached HMM
(fig1 and the state plots); results/experiments/exp02/ (transition_contrast, dwell).
Never reads the test split unless `mode: test` is set after the final run.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
import yaml  # noqa: E402
from matplotlib.colors import TwoSlopeNorm  # noqa: E402
from matplotlib.patches import Circle, FancyArrowPatch  # noqa: E402

from hmm_agents.config import ROOT, load_config  # noqa: E402
from hmm_agents.evaluate import ORACLE_METHOD, paired_diff  # noqa: E402
from hmm_agents.parsing import ACTIONS, SYMBOLS  # noqa: E402
from hmm_agents.splits import load_folds  # noqa: E402

# NeurIPS text width is 5.5 in; a half-width figure is about 2.7 in.
FULL_W, HALF_W = 5.5, 2.7
COL = {"pos": "#1f6f5c", "neg": "#b3402b", "neutral": "#7a8580", "ink": "#1b2420",
       "lines": ["#1f6f5c", "#c07a12", "#3b5ba5", "#8a3b8f"]}
STYLE = {
    "font.size": 8, "axes.titlesize": 8, "axes.labelsize": 8, "legend.fontsize": 7,
    "xtick.labelsize": 7, "ytick.labelsize": 7, "font.family": "serif",
    "font.serif": ["Times New Roman", "Times", "Nimbus Roman", "DejaVu Serif"],
    "mathtext.fontset": "stix", "axes.spines.top": False, "axes.spines.right": False,
    "axes.linewidth": 0.6, "xtick.major.width": 0.6, "ytick.major.width": 0.6,
    "savefig.bbox": "tight", "savefig.pad_inches": 0.02, "pdf.fonttype": 42,
}


# ---------------------------------------------------------------------------
# shared helpers
# ---------------------------------------------------------------------------

def save(fig, out: Path, name: str) -> None:
    for ext in ("pdf", "png"):
        fig.savefig(out / f"{name}.{ext}", dpi=300 if ext == "png" else None)
    plt.close(fig)
    print(f"  wrote {out / name}.pdf")


ACTION_LETTER = {"inspect": "I", "edit": "E", "test": "T", "submit": "S", "other": "O",
                 "idle": "Z"}


def short_symbol(i: int) -> str:
    a, e = SYMBOLS[i].split("+")
    return f"{a}{'+' if e == 'ok' else '!'}"


class Results:
    """Loads predictions / metrics of the models listed in figures.yaml, by short key."""

    def __init__(self, spec: dict, cfg: dict, results_dir: Path):
        self.spec, self.cfg, self.dir = spec, cfg, results_dir
        self.mode, self.seed = spec["mode"], spec.get("seed", 0)
        self._pred: dict[str, pd.DataFrame] = {}

    def model(self, key: str) -> dict:
        if key not in self.spec["models"]:
            raise SystemExit(f"model {key!r} is not listed under `models:` in figures.yaml")
        return self.spec["models"][key]

    def label(self, key: str) -> str:
        return self.model(key).get("label", key)

    def exp_dir(self, key: str) -> Path:
        d = self.dir / self.model(key)["exp"] / self.mode
        if not (d / "predictions.parquet").exists():
            raise SystemExit(f"no results for {key!r}: {d}/predictions.parquet is missing.\n"
                             f"Run: .venv/bin/python scripts/run_experiment.py "
                             f"configs/experiments/{self.model(key)['exp']}.yaml --mode {self.mode}")
        return d

    def _resolve(self, key: str, available: set[str]) -> str:
        m = self.model(key)["method"]
        for cand in (m, f"{m}@s{self.seed}"):
            if cand in available:
                return cand
        raise SystemExit(f"{key!r}: method {m!r} not in {self.exp_dir(key)}.\n"
                         f"Available: {sorted(available)}")

    def predictions(self, key: str) -> pd.DataFrame:
        """The model's predictions, with method renamed to the short key."""
        if key not in self._pred:
            path = self.exp_dir(key) / "predictions.parquet"
            p = pd.read_parquet(path)
            m = self._resolve(key, set(p["method"]))
            self._pred[key] = p[p["method"] == m].assign(method=key).reset_index(drop=True)
        return self._pred[key]

    def metrics(self, key: str) -> pd.DataFrame:
        m = pd.read_csv(self.exp_dir(key) / "metrics.csv")
        return m[m["method"] == self._resolve(key, set(m["method"]))]

    def oracle(self, key: str) -> pd.DataFrame:
        m = pd.read_csv(self.exp_dir(key) / "metrics.csv")
        return m[m["method"] == ORACLE_METHOD]

    def fingerprint(self, keys) -> str:
        """Changes when any input predictions file or the key -> method mapping changes."""
        items = []
        for k in sorted(set(keys)):
            path = self.exp_dir(k) / "predictions.parquet"
            st = path.stat()
            items.append([k, self.model(k)["method"], self.model(k)["exp"], self.mode, self.seed,
                          st.st_size, st.st_mtime_ns])
        return hashlib.sha256(json.dumps(items).encode()).hexdigest()[:12]

    def paired(self, a: str, b: str, n_boot: int) -> pd.DataFrame:
        """metric(b) - metric(a) per cohort and t (paired issue bootstrap, evaluate.py)."""
        pred = pd.concat([self.predictions(a), self.predictions(b)], ignore_index=True)
        if self.mode == "cv":  # AUROC within folds (dev_docs/10)
            pred["fold"] = pred["instance_id"].map(
                load_folds(ROOT / self.cfg["split"]["folds_file"]))
            if pred["fold"].isna().any():
                raise SystemExit("some CV runs have no fold in configs/folds.csv")
        ev = self.cfg["eval"]
        return paired_diff(pred, a, b, n_boot, self.cfg["seed"], ev["fixed_min_steps"], None)


def cached_pairs(res: Results, pairs: list[tuple[str, str]], path: Path, n_boot: int,
                 recompute: bool, replot: bool) -> pd.DataFrame:
    """Paired differences for several (a, b), stored in one CSV with a fingerprint."""
    keys = [k for p in pairs for k in p]
    fp = None if replot else f"{res.fingerprint(keys)}-{n_boot}"
    if path.exists() and not recompute:
        old = pd.read_csv(path)
        have = set(zip(old["a"], old["b"]))
        if replot or (old["fingerprint"].iloc[0] == fp and set(pairs) <= have):
            return old
    if replot:
        raise SystemExit(f"--replot: {path} does not exist yet; run without --replot first")
    rows = []
    for a, b in pairs:
        print(f"  bootstrapping {b} - {a} ({n_boot} resamples) ...")
        rows.append(res.paired(a, b, n_boot))
    out = pd.concat(rows, ignore_index=True).assign(fingerprint=fp)
    out.to_csv(path, index=False)
    return out


# ---------------------------------------------------------------------------
# FINALIZED - Figure 1: learned modes + one run under the filter
# ---------------------------------------------------------------------------

def longest_runs(path: np.ndarray, K: int, min_len: int) -> tuple[np.ndarray, np.ndarray]:
    """Per state: was it held >= min_len consecutive steps, and the first step it was."""
    entered, first = np.zeros(K, bool), np.full(K, -1)
    start = 0
    for s in range(1, len(path) + 1):
        if s == len(path) or path[s] != path[start]:
            k = path[start]
            if s - start >= min_len and not entered[k]:
                entered[k], first[k] = True, start
            start = s
    return entered, first


def state_table(hmm, runs: pd.DataFrame, f1: dict) -> pd.DataFrame:
    """Per state: emissions, expected stay, entry rate, success if entered, entry step."""
    K = hmm.n_states
    paths = hmm.viterbi([np.asarray(s) for s in runs["symbols"]])
    success = runs["target"].to_numpy(bool)
    ent = np.zeros((len(runs), K), bool)
    first = np.full((len(runs), K), -1)
    occ = np.zeros((len(runs), K))
    for i, p in enumerate(paths):
        ent[i], first[i] = longest_runs(p, K, f1["enter_run"])
        occ[i] = np.bincount(p, minlength=K) / len(p)
    exit_ctx = (runs["exit_status"].astype(str).str.contains("context").to_numpy()
                if "exit_status" in runs else None)  # interpretation only, never a feature
    base = success.mean()
    rows = []
    for k in range(K):
        top = np.argsort(-hmm.emissionprob_[k])[:3]
        e = ent[:, k]
        rate = e.mean()
        ok = rate >= f1["min_enter_rate"]
        s_if = success[e].mean() if ok else np.nan
        dwell = 1.0 / max(1.0 - hmm.transmat_[k, k], 1e-9)
        rows.append({
            "state": k,
            "top_symbols": ", ".join(f"{SYMBOLS[v]} {hmm.emissionprob_[k, v]:.2f}" for v in top),
            "main_symbol": SYMBOLS[top[0]],
            "expected_stay": dwell,
            "enter_rate": rate,
            "success_if_entered": s_if,
            "n_entered": int(e.sum()),
            "median_entry_step": float(np.median(first[e, k])) if ok else np.nan,
            "ends_out_of_context": exit_ctx[e].mean() if ok and exit_ctx is not None else np.nan,
            "occupancy_success": occ[success, k].mean(),
            "occupancy_failure": occ[~success, k].mean(),
            "is_trap": bool(ok and s_if < f1["trap_ratio"] * base
                            and dwell >= f1["trap_min_dwell"]),
        })
    out = pd.DataFrame(rows)
    out.attrs["base_rate"] = base
    return out


def pick_example(hmm, runs: pd.DataFrame, traps: list[int], f1: dict, seed: int) -> int:
    """A failing run whose filtered argmax enters a trap (causal rule) at steps 5-12 and
    that is long enough to show the stay."""
    T = f1["example_steps"]
    cand = runs[(~runs["target"].astype(bool)) & (runs["n_steps"] >= T)]
    cand = cand.sample(min(len(cand), 3000), random_state=seed)
    filt = hmm.filter([np.asarray(s[:T]) for s in cand["symbols"]])
    for rid, f in zip(cand["run_id"], filt):
        ent, first = longest_runs(f.argmax(1), hmm.n_states, f1["enter_run"])
        for k in traps:
            if ent[k] and 5 <= first[k] <= 12 and (f.argmax(1)[first[k]:] == k).mean() > 0.6:
                return int(rid)
    return int(cand["run_id"].iloc[0])  # no clean example: fall back to any failing run


def compute_fig1(spec, cfg, data_dir: Path, cache_dir: Path | None) -> None:
    from hmm_agents.models.feature_lr import fit_or_load_hmm

    f1 = spec["fig1"]
    runs = pd.read_parquet(cfg["paths"]["processed"] / "runs.parquet")
    if "test" in f1["interpret_splits"]:
        raise SystemExit("fig1 must not use the test split")
    train = runs[runs["split"].isin(["hmm_train", "clf_train"])].reset_index(drop=True)
    print(f"  loading / fitting the HMM on {len(train):,} train runs (cached after the first fit)")
    hmm = fit_or_load_hmm(train, f1["hmm"], spec.get("seed", 0), cache_dir)

    sub = runs[runs["split"].isin(f1["interpret_splits"])]
    if f1.get("max_runs") and len(sub) > f1["max_runs"]:
        sub = sub.sample(f1["max_runs"], random_state=spec.get("seed", 0))
    print(f"  Viterbi on {len(sub):,} runs ...")
    states = state_table(hmm, sub.reset_index(drop=True), f1)
    states["base_rate"] = states.attrs["base_rate"]
    states.to_csv(data_dir / "fig1_states.csv", index=False)
    edges = pd.DataFrame([{"from": j, "to": k, "p": hmm.transmat_[j, k]}
                          for j in range(hmm.n_states) for k in range(hmm.n_states)])
    edges.to_csv(data_dir / "fig1_transitions.csv", index=False)
    pd.DataFrame(hmm.emissionprob_, columns=SYMBOLS).rename_axis("state").to_csv(
        data_dir / "fig1_emissions.csv")

    traps = list(states.loc[states["is_trap"]].sort_values("success_if_entered")["state"])
    rid = f1.get("example_run_id") or pick_example(hmm, sub, traps or list(range(hmm.n_states)),
                                                   f1, spec.get("seed", 0))
    row = runs.loc[runs["run_id"] == rid]
    if row.empty:
        raise SystemExit(f"example_run_id {rid} not found")
    row = row.iloc[0]
    if row["split"] == "test":
        raise SystemExit("example run is from the test split; pick another")
    sym = np.asarray(row["symbols"][: f1["example_steps"]])
    filt = hmm.filter([sym])[0]
    ex = pd.DataFrame(filt, columns=[f"p_state_{k}" for k in range(hmm.n_states)])
    ex.insert(0, "symbol", sym)
    ex.insert(0, "step", np.arange(1, len(sym) + 1))
    ex["run_id"], ex["instance_id"], ex["solved"] = rid, row["instance_id"], bool(row["target"])
    ex.to_csv(data_dir / "fig1_example.csv", index=False)

    pd.set_option("display.width", 160)
    print("\n  States (fill `state_names` in configs/figures.yaml from this):")
    print(states[["state", "top_symbols", "expected_stay", "enter_rate", "success_if_entered",
                  "median_entry_step", "is_trap"]].round(3).to_string(index=False))
    print(f"  example run: run_id {rid} ({row['instance_id']})\n")


def state_label(k: int, st: pd.Series, names: dict) -> str:
    return names.get(k) or names.get(str(k)) or short_symbol(SYMBOLS.index(st["main_symbol"]))


def plot_fig1(spec, data_dir: Path, out: Path) -> None:
    f1 = spec["fig1"]
    names = {int(k): v for k, v in (f1.get("state_names") or {}).items()}
    st = pd.read_csv(data_dir / "fig1_states.csv")
    tr = pd.read_csv(data_dir / "fig1_transitions.csv")
    ex = pd.read_csv(data_dir / "fig1_example.csv")
    K, base = len(st), float(st["base_rate"].iloc[0])

    fig = plt.figure(figsize=(FULL_W, 2.8))
    gs = fig.add_gridspec(1, 2, width_ratios=[1.1, 1.0], wspace=0.38)
    ax = fig.add_subplot(gs[0])
    axb = fig.add_subplot(gs[1])

    # ---- (a) mode graph -------------------------------------------------------------
    cmap = plt.get_cmap("RdYlGn")
    vmax = max(0.35, np.nanmax(st["success_if_entered"].to_numpy()) + 0.02)
    norm = TwoSlopeNorm(vmin=0.0, vcenter=base, vmax=vmax)
    ang = np.pi / 2 - 2 * np.pi * np.arange(K) / K
    pos = np.c_[1.35 * np.cos(ang), np.sin(ang)]  # an oval uses the panel's width
    stay = st["expected_stay"].to_numpy()
    r = 0.15 + 0.08 * np.clip(np.log10(stay) / 2, 0, 1)  # bigger = stickier

    for _, e in tr[(tr["from"] != tr["to"]) & (tr["p"] >= f1["edge_min"])].iterrows():
        j, k = int(e["from"]), int(e["to"])
        d = pos[k] - pos[j]
        u = d / np.linalg.norm(d)
        a = FancyArrowPatch(pos[j] + u * (r[j] + 0.02), pos[k] - u * (r[k] + 0.03),
                            connectionstyle="arc3,rad=0.18", arrowstyle="-|>",
                            mutation_scale=6, lw=0.4 + 2.2 * e["p"],
                            color=COL["neutral"], alpha=0.75, zorder=1)
        ax.add_patch(a)
    for k in range(K):
        s = st.iloc[k]
        sif = s["success_if_entered"]
        face = "#d9dcda" if np.isnan(sif) else cmap(norm(sif))
        ax.add_patch(Circle(pos[k], r[k], facecolor=face, zorder=2,
                            edgecolor=COL["neg"] if s["is_trap"] else COL["ink"],
                            lw=1.3 if s["is_trap"] else 0.5))
        rate = "–" if np.isnan(sif) else f"{100 * sif:.0f}%" if sif >= 0.095 else f"{100 * sif:.1f}%"
        ax.text(*pos[k], rate, ha="center", va="center", fontsize=6, zorder=3, color=COL["ink"])
        lab = f"{state_label(k, s, names)}\n~{stay[k]:.0f} step{'s' if stay[k] >= 1.5 else ''}"
        ax.text(pos[k, 0], pos[k, 1] - r[k] - 0.03, lab, ha="center", va="top", fontsize=5.8,
                linespacing=1.0, zorder=4,
                color=COL["neg"] if s["is_trap"] else COL["ink"],
                fontweight="bold" if s["is_trap"] else "normal",
                bbox=dict(boxstyle="square,pad=0.05", fc="white", ec="none", alpha=0.7))
    ax.set_xlim(-1.75, 1.75); ax.set_ylim(-1.85, 1.3)
    ax.set_aspect("equal"); ax.axis("off")
    ax.set_title("(a) Learned modes: success rate if entered", loc="left", pad=14)
    sm = plt.cm.ScalarMappable(norm=norm, cmap=cmap)
    cax = ax.inset_axes([0.2, 0.02, 0.6, 0.03])  # inside the panel: keeps (a) full size
    cb = fig.colorbar(sm, cax=cax, orientation="horizontal")
    cb.set_ticks([0, base, vmax]); cb.ax.tick_params(labelsize=6, length=2)
    cb.set_ticklabels(["0%", f"base {100 * base:.0f}%", f"{100 * vmax:.0f}%"])
    cb.outline.set_linewidth(0.4)

    # ---- (b) one run under the forward filter -----------------------------------------
    P = ex[[f"p_state_{k}" for k in range(K)]].to_numpy().T  # K x T
    order = np.argsort(-st["success_if_entered"].fillna(1.0).to_numpy())  # traps at bottom
    T = P.shape[1]
    axb.imshow(P[order], aspect="auto", cmap="Greys", vmin=0, vmax=1,
               extent=(0.5, T + 0.5, K - 0.5, -0.5), interpolation="nearest")
    axb.set_yticks(range(K))
    axb.set_yticklabels([state_label(k, st.iloc[k], names) for k in order], fontsize=6)
    for tick, k in zip(axb.get_yticklabels(), order):
        if st.iloc[k]["is_trap"]:
            tick.set_color(COL["neg"]); tick.set_fontweight("bold")
    # symbol strip above the heatmap: action initial, red if the step errored
    for s, v in zip(ex["step"], ex["symbol"]):
        a, e = SYMBOLS[int(v)].split("+")
        axb.text(s, -0.62, ACTION_LETTER[a], ha="center", va="bottom", fontsize=5.5,
                 color=COL["neg"] if e == "err" else COL["ink"],
                 fontweight="bold" if e == "err" else "normal", clip_on=False)
    # causal "entered" marker for the first trap the run enters
    am = P.argmax(0)
    traps = set(st.loc[st["is_trap"], "state"].astype(int))
    for k in sorted(traps, key=lambda k: st.iloc[k]["success_if_entered"]):
        ent, first = longest_runs(am, K, f1["enter_run"])
        if ent[k]:
            x = first[k] + f1["enter_run"] - 0.5  # left edge of the step where entered_k = 1
            axb.axvline(x, color=COL["neg"], lw=0.8, ls="--")
            axb.text(x + 0.3, K - 0.6, "trap entered", color=COL["neg"], fontsize=6, va="bottom")
            break
    axb.set_xlabel("step")
    axb.set_xlim(0.5, T + 0.5)
    axb.tick_params(axis="y", length=0)
    for sp in axb.spines.values():
        sp.set_visible(False)
    legend = "  ".join(f"{ACTION_LETTER[a]}={a}" for a in ACTIONS)
    axb.set_title("(b) A failing run: filtered P(mode | steps 1..t)", loc="left", pad=14)
    axb.text(0.0, -0.2, f"{legend};  red = error", transform=axb.transAxes, fontsize=5.5,
             color=COL["neutral"], va="top")
    save(fig, out, "fig1_hmm")


# ---------------------------------------------------------------------------
# FINALIZED - Figure 2: paired difference vs t
# ---------------------------------------------------------------------------

METRIC_LABEL = {"auroc": r"$\Delta$AUROC", "auroc_wi": r"$\Delta$AUROC within issue"}


def plot_fig2(spec, res: Results, d: pd.DataFrame, out: Path) -> None:
    f2 = spec["fig2"]
    metrics = f2.get("metrics", ["auroc"])
    fig, axes = plt.subplots(1, len(metrics), figsize=(HALF_W * len(metrics), 2.0), squeeze=False)
    for ax, m in zip(axes[0], metrics):
        for i, p in enumerate(f2["pairs"]):
            g = d[(d["a"] == p["a"]) & (d["b"] == p["b"]) & (d["cohort"] == "alive")].sort_values("t")
            c = COL["lines"][i % len(COL["lines"])]
            ax.fill_between(g["t"], g[f"d_{m}_lo"], g[f"d_{m}_hi"], color=c, alpha=0.15, lw=0)
            ax.plot(g["t"], g[f"d_{m}"], marker="o", ms=3, lw=1.2, color=c,
                    label=p.get("label") or f"{res.label(p['b'])} vs {res.label(p['a'])}")
        ax.axhline(0, color=COL["ink"], lw=0.6, ls="--")
        ax.set_xlabel("prefix length $t$ (steps observed)")
        ax.set_ylabel(METRIC_LABEL.get(m, m))
        ax.set_xticks(sorted(d["t"].unique()))
    axes[0, 0].legend(frameon=False, loc="lower left", bbox_to_anchor=(0, 1.0), borderaxespad=0.2)
    fig.tight_layout()
    save(fig, out, "fig2_delta_auroc")


# ---------------------------------------------------------------------------
# FINALIZED - Figure 3: forest plot vs baseline
# ---------------------------------------------------------------------------

def plot_fig3(spec, res: Results, d: pd.DataFrame, out: Path) -> None:
    f3, t = spec["fig3"], spec["t_primary"]
    base = f3["baseline"]
    d = d[(d["a"] == base) & (d["cohort"] == "alive") & (d["t"] == t)]
    d = d[d["b"].isin(f3["models"])].set_index("b").loc[[m for m in f3["models"] if m != base]]
    d = d.sort_values("d_auroc")
    y = np.arange(len(d))
    fig, axes = plt.subplots(1, 2, figsize=(HALF_W + 0.6, 0.22 * len(d) + 0.85), sharey=True,
                             sharex=True)  # same scale: shows how much shrinks within issue
    for ax, m, title in zip(axes, ["auroc", "auroc_wi"], ["pooled", "within issue"]):
        lo, hi, pt = d[f"d_{m}_lo"], d[f"d_{m}_hi"], d[f"d_{m}"]
        col = np.where(lo > 0, COL["pos"], np.where(hi < 0, COL["neg"], COL["neutral"]))
        ax.hlines(y, lo, hi, color=col, lw=1.2)
        ax.scatter(pt, y, color=col, s=12, zorder=3)
        ax.axvline(0, color=COL["ink"], lw=0.6, ls="--")
        ax.set_title(title)
        ax.set_xlabel("")
        ax.tick_params(axis="y", length=0)
    axes[0].set_yticks(y)
    axes[0].set_yticklabels([res.label(k) for k in d.index])
    fig.supxlabel(rf"$\Delta$AUROC vs {res.label(base)}", fontsize=8, x=0.62)
    fig.tight_layout()
    axes[1].text(1.0, -0.08 * 12 / max(len(d), 1), f"$t={t}$", transform=axes[1].transAxes,
                 ha="right", va="top", fontsize=7, color=COL["neutral"])
    save(fig, out, "fig3_models")


# ---------------------------------------------------------------------------
# FINALIZED - Table 1
# ---------------------------------------------------------------------------

def compute_table1(spec, res: Results, data_dir: Path) -> None:
    tb = spec["table1"]
    rows = []
    for k in tb["models"]:
        m = res.metrics(k)
        m = m[(m["cohort"] == "alive") & (m["t"].isin(tb["t"]))]
        rows += [{"key": k, "label": res.label(k), "t": int(r["t"]), "auroc": r["auroc"],
                  "auroc_wi": r.get("auroc_wi", np.nan)} for _, r in m.iterrows()]
    o = res.oracle(tb["models"][0])
    o = o[(o["cohort"] == "alive") & (o["t"].isin(tb["t"]))]
    rows += [{"key": "oracle", "label": "Issue difficulty (oracle)", "t": int(r["t"]),
              "auroc": r["auroc"], "auroc_wi": np.nan} for _, r in o.iterrows()]
    pd.DataFrame(rows).to_csv(data_dir / "table1.csv", index=False)


def plot_table1(spec, data_dir: Path, out: Path) -> None:
    d = pd.read_csv(data_dir / "table1.csv")
    ts = spec["table1"]["t"]
    models = [k for k in dict.fromkeys(d["key"]) if k != "oracle"]
    best = {(m, t): d[(d["key"] != "oracle") & (d["t"] == t)][m].max()
            for m in ("auroc", "auroc_wi") for t in ts}

    def cell(k, t, m):
        v = d[(d["key"] == k) & (d["t"] == t)][m]
        if v.empty or np.isnan(v.iloc[0]):
            return "--"
        s = f"{v.iloc[0]:.3f}".lstrip("0")
        return f"\\textbf{{{s}}}" if k != "oracle" and np.isclose(v.iloc[0], best[(m, t)]) else s

    n = len(ts)
    lines = [
        "% Generated by scripts/make_figures.py from configs/figures.yaml. Do not edit by hand.",
        f"\\begin{{tabular}}{{@{{}}l{'c' * n}{'c' * n}@{{}}}}",
        "\\toprule",
        f" & \\multicolumn{{{n}}}{{c}}{{AUROC (pooled)}} & "
        f"\\multicolumn{{{n}}}{{c}}{{AUROC within issue}} \\\\",
        f"\\cmidrule(lr){{2-{n + 1}}} \\cmidrule(lr){{{n + 2}-{2 * n + 1}}}",
        "Model & " + " & ".join(f"$t={t}$" for t in ts * 2) + " \\\\",
        "\\midrule",
    ]
    for k in models + (["oracle"] if "oracle" in set(d["key"]) else []):
        if k == "oracle":
            lines.append("\\midrule")
        lab = d.loc[d["key"] == k, "label"].iloc[0].replace("&", "\\&")
        cells = [cell(k, t, "auroc") for t in ts] + [cell(k, t, "auroc_wi") for t in ts]
        lines.append(f"{lab} & " + " & ".join(cells) + " \\\\")
    lines += ["\\bottomrule", "\\end{tabular}", ""]
    (out / "table1.tex").write_text("\n".join(lines), encoding="utf-8")
    print(f"  wrote {out / 'table1.tex'}")


# ---------------------------------------------------------------------------
# OPTIONAL plots (not in the paper unless we decide otherwise)
# ---------------------------------------------------------------------------

def _models_or(spec, name, default_key="table1"):
    return (spec.get(name) or {}).get("models") or spec[default_key]["models"]


def plot_auroc_vs_t(spec, res: Results, out: Path) -> None:
    """Raw AUROC vs t per model with 95% CI bands (metrics.csv)."""
    fig, ax = plt.subplots(figsize=(HALF_W, 2.0))
    for i, k in enumerate(_models_or(spec, "auroc_vs_t")):
        m = res.metrics(k)
        m = m[m["cohort"] == "alive"].sort_values("t")
        c = plt.get_cmap("tab10")(i)
        ax.fill_between(m["t"], m["auroc_lo"], m["auroc_hi"], color=c, alpha=0.12, lw=0)
        ax.plot(m["t"], m["auroc"], marker="o", ms=2.5, lw=1, color=c, label=res.label(k))
    ax.set_xlabel("prefix length $t$"); ax.set_ylabel("AUROC")
    ax.legend(frameon=False, fontsize=6)
    fig.tight_layout(); save(fig, out, "opt_auroc_vs_t")


def plot_pooled_vs_within(spec, res: Results, out: Path) -> None:
    """Pooled vs within-issue AUROC at t_primary, with the issue-difficulty oracle."""
    t, keys = spec["t_primary"], _models_or(spec, "pooled_vs_within")
    rows = []
    for k in keys:
        m = res.metrics(k)
        r = m[(m["cohort"] == "alive") & (m["t"] == t)].iloc[0]
        rows.append(r)
    y = np.arange(len(keys))
    fig, ax = plt.subplots(figsize=(HALF_W + 0.4, 0.22 * len(keys) + 0.7))
    for off, metric, c, lab in [(-0.18, "auroc", COL["lines"][0], "pooled"),
                                (0.18, "auroc_wi", COL["lines"][1], "within issue")]:
        v = np.array([r[metric] for r in rows])
        lo = v - np.array([r[f"{metric}_lo"] for r in rows])
        hi = np.array([r[f"{metric}_hi"] for r in rows]) - v
        ax.barh(y + off, v - 0.5, left=0.5, height=0.34, color=c, label=lab)
        ax.errorbar(v, y + off, xerr=[lo, hi], fmt="none", ecolor=COL["ink"], lw=0.6)
    o = res.oracle(keys[0])
    o = o[(o["cohort"] == "alive") & (o["t"] == t)]
    if len(o):
        ax.axvline(o["auroc"].iloc[0], color=COL["neg"], ls="--", lw=0.8)
        ax.text(o["auroc"].iloc[0], len(keys) - 0.4, " oracle", color=COL["neg"], fontsize=6)
    ax.set_yticks(y); ax.set_yticklabels([res.label(k) for k in keys])
    ax.set_xlabel(f"AUROC at $t={t}$ (0.5 = chance)"); ax.set_xlim(0.5, None)
    ax.legend(frameon=False, loc="lower center", bbox_to_anchor=(0.5, 1.0), ncol=2)
    ax.invert_yaxis()
    fig.tight_layout(); save(fig, out, "opt_pooled_vs_within")


def plot_tradeoff(spec, res: Results, out: Path) -> None:
    """Stopping the riskiest q% at t: successes lost and compute saved (tradeoff.csv)."""
    cfg_ = spec.get("tradeoff") or {}
    t = cfg_.get("t", spec["t_primary"])
    fig, axes = plt.subplots(1, 2, figsize=(FULL_W * 0.75, 2.0))
    for i, k in enumerate(_models_or(spec, "tradeoff")):
        tr = pd.read_csv(res.exp_dir(k) / "tradeoff.csv")
        tr = tr[(tr["method"] == res._resolve(k, set(tr["method"]))) & (tr["t"] == t)]
        for ax, col in zip(axes, ["successes_lost", "compute_saved"]):
            ax.plot(100 * tr["stop_frac"], 100 * tr[col], marker="o", ms=2.5, lw=1,
                    color=plt.get_cmap("tab10")(i), label=res.label(k))
    for ax, ylab in zip(axes, ["successful runs lost (%)", "remaining compute saved (%)"]):
        q = np.array([0, 50])
        ax.plot(q, q, color=COL["neutral"], ls=":", lw=0.8, label="random stopping")
        ax.set_xlabel(f"runs stopped at $t={t}$ (%)"); ax.set_ylabel(ylab)
    axes[0].legend(frameon=False, fontsize=6)
    fig.tight_layout(); save(fig, out, "opt_tradeoff")


def _state_names(spec, st):
    names = {int(k): v for k, v in ((spec["fig1"].get("state_names")) or {}).items()}
    return [state_label(k, st.iloc[k], names) for k in range(len(st))]


def plot_trap_bars(spec, data_dir: Path, out: Path) -> None:
    """Success rate if entered, per state, against the base rate (fig1 data)."""
    st = pd.read_csv(data_dir / "fig1_states.csv")
    base = float(st["base_rate"].iloc[0])
    st = st.assign(name=_state_names(spec, st)).dropna(subset=["success_if_entered"])
    st = st.sort_values("success_if_entered")
    fig, ax = plt.subplots(figsize=(HALF_W, 0.2 * len(st) + 0.6))
    ax.barh(st["name"], 100 * st["success_if_entered"],
            color=np.where(st["is_trap"], COL["neg"], COL["neutral"]))
    ax.axvline(100 * base, color=COL["ink"], ls="--", lw=0.7)
    ax.text(100 * base, len(st) - 0.4, f" base {100 * base:.1f}%", fontsize=6)
    ax.set_xlabel("success rate if entered (%)")
    fig.tight_layout(); save(fig, out, "opt_trap_bars")


def plot_occupancy(spec, data_dir: Path, out: Path) -> None:
    """Mean share of steps in each state (Viterbi), successful vs failing runs."""
    st = pd.read_csv(data_dir / "fig1_states.csv")
    names = _state_names(spec, st)
    x = np.arange(len(st))
    fig, ax = plt.subplots(figsize=(FULL_W * 0.7, 1.9))
    ax.bar(x - 0.2, st["occupancy_success"], 0.4, color=COL["pos"], label="solved")
    ax.bar(x + 0.2, st["occupancy_failure"], 0.4, color=COL["neg"], label="failed")
    ax.set_xticks(x); ax.set_xticklabels(names, rotation=30, ha="right")
    ax.set_ylabel("share of steps"); ax.legend(frameon=False)
    fig.tight_layout(); save(fig, out, "opt_occupancy")


def _heatmap(ax, M, rows, cols, cmap):
    ax.imshow(M, cmap=cmap, vmin=0, vmax=max(M.max(), 1e-9), aspect="auto")
    ax.set_xticks(range(len(cols))); ax.set_xticklabels(cols, rotation=60, ha="right", fontsize=6)
    ax.set_yticks(range(len(rows))); ax.set_yticklabels(rows, fontsize=6)
    for (i, j), v in np.ndenumerate(M):
        if v >= 0.05:
            ax.text(j, i, f"{v:.2f}"[1:] if v < 1 else "1", ha="center", va="center",
                    fontsize=5, color="white" if v > 0.6 * M.max() else COL["ink"])
    for sp in ax.spines.values():
        sp.set_visible(False)


def plot_emissions(spec, data_dir: Path, out: Path) -> None:
    st = pd.read_csv(data_dir / "fig1_states.csv")
    E = pd.read_csv(data_dir / "fig1_emissions.csv", index_col=0)
    fig, ax = plt.subplots(figsize=(FULL_W * 0.75, 0.22 * len(E) + 1.0))
    _heatmap(ax, E.to_numpy(), _state_names(spec, st), list(E.columns), "Blues")
    ax.set_title("P(symbol | state)")
    fig.tight_layout(); save(fig, out, "opt_emissions")


def plot_transitions(spec, data_dir: Path, out: Path) -> None:
    st = pd.read_csv(data_dir / "fig1_states.csv")
    tr = pd.read_csv(data_dir / "fig1_transitions.csv")
    K = len(st)
    A = tr.pivot(index="from", columns="to", values="p").to_numpy()
    names = _state_names(spec, st)
    fig, ax = plt.subplots(figsize=(0.32 * K + 1.4, 0.3 * K + 1.0))
    _heatmap(ax, A, names, names, "Purples")
    ax.set_xlabel("to"); ax.set_ylabel("from")
    fig.tight_layout(); save(fig, out, "opt_transitions")


def _train_runs(cfg) -> pd.DataFrame:
    runs = pd.read_parquet(cfg["paths"]["processed"] / "runs.parquet",
                           columns=["instance_id", "split", "target", "n_steps"])
    return runs[runs["split"].isin(["hmm_train", "clf_train"])]


def plot_run_lengths(spec, cfg, out: Path) -> None:
    """Run length histogram, solved vs failed (train runs only)."""
    r = _train_runs(cfg)
    bins = np.arange(0, min(r["n_steps"].quantile(0.99), 150) + 5, 5)
    fig, ax = plt.subplots(figsize=(HALF_W, 1.9))
    for solved, c, lab in [(True, COL["pos"], "solved"), (False, COL["neg"], "failed")]:
        ax.hist(r.loc[r["target"] == solved, "n_steps"], bins=bins, density=True,
                histtype="step", lw=1.2, color=c, label=lab)
    ax.set_xlabel("steps in run"); ax.set_ylabel("density"); ax.legend(frameon=False)
    fig.tight_layout(); save(fig, out, "opt_run_lengths")


def plot_issue_solve_rates(spec, cfg, out: Path) -> None:
    """Per-issue solve rate: most issues are almost always or almost never solved."""
    rate = _train_runs(cfg).groupby("instance_id")["target"].mean()
    fig, ax = plt.subplots(figsize=(HALF_W, 1.9))
    ax.hist(rate, bins=np.linspace(0, 1, 21), color=COL["neutral"])
    ax.set_xlabel("share of an issue's runs that succeed"); ax.set_ylabel("issues")
    fig.tight_layout(); save(fig, out, "opt_issue_solve_rates")


def plot_coefficients(spec, res: Results, out: Path) -> None:
    """Largest weights (positive = more likely to fail). Correlated features make single
    weights unstable: indicative only (dev_docs/08)."""
    c = spec.get("coefficients") or {}
    k, t, top = c.get("model", "hmm"), c.get("t", spec["t_primary"]), c.get("top", 15)
    co = pd.read_csv(res.exp_dir(k) / "coefficients.csv")
    co = co[(co["method"] == res._resolve(k, set(co["method"]))) & (co["t"] == t)]
    co = co.groupby("feature")["coef"].mean()  # mean over folds / fits
    co = co.reindex(co.abs().sort_values().index[-top:])
    fig, ax = plt.subplots(figsize=(HALF_W, 0.16 * len(co) + 0.6))
    ax.barh(co.index, co.values, color=np.where(co.values > 0, COL["neg"], COL["pos"]))
    ax.axvline(0, color=COL["ink"], lw=0.6)
    ax.set_xlabel(f"weight at $t={t}$ (+ = riskier)"); ax.tick_params(axis="y", labelsize=6)
    fig.tight_layout(); save(fig, out, "opt_coefficients")


def _exp02(cfg, name: str) -> pd.DataFrame:
    path = cfg["paths"]["results"] / "experiments" / "exp02" / name
    if not path.exists():
        raise SystemExit(f"{path} missing: run scripts/experiments/exp02_model_explanations.py")
    return pd.read_csv(path)


def plot_transition_contrast(spec, cfg, out: Path) -> None:
    """log A_fail / A_success of the class-conditional HMM (exp02). Its states start from
    the same cached HMM as fig1, so fig1's state_names apply."""
    tc = _exp02(cfg, "transition_contrast.csv")
    K = int(tc["from"].max()) + 1
    M = tc.pivot(index="from", columns="to", values="log_ratio").to_numpy()
    rare = tc.pivot(index="from", columns="to",
                    values="p_fail").to_numpy() + tc.pivot(index="from", columns="to",
                                                           values="p_success").to_numpy() < 0.02
    M = np.where(rare, np.nan, M)
    names = {int(k): v for k, v in ((spec["fig1"].get("state_names")) or {}).items()}
    lab = [names.get(k, f"S{k}") for k in range(K)]
    lim = np.nanmax(np.abs(M))
    fig, ax = plt.subplots(figsize=(0.32 * K + 1.8, 0.3 * K + 1.0))
    im = ax.imshow(M, cmap="RdBu_r", vmin=-lim, vmax=lim)
    ax.set_xticks(range(K)); ax.set_xticklabels(lab, rotation=60, ha="right", fontsize=6)
    ax.set_yticks(range(K)); ax.set_yticklabels(lab, fontsize=6)
    ax.set_xlabel("to"); ax.set_ylabel("from")
    fig.colorbar(im, ax=ax, label="log A_fail / A_success", shrink=0.8)
    fig.tight_layout(); save(fig, out, "opt_transition_contrast")


def plot_dwell(spec, cfg, out: Path) -> None:
    """P(stay >= 10 steps) per state: geometric (plain HMM) vs explicit-duration HMM."""
    dw = _exp02(cfg, "dwell.csv")
    names = {int(k): v for k, v in ((spec["fig1"].get("state_names")) or {}).items()}
    x = np.arange(len(dw))
    fig, ax = plt.subplots(figsize=(FULL_W * 0.7, 1.9))
    ax.bar(x - 0.2, dw["hmm_P(d>=10)"], 0.4, color=COL["neutral"], label="plain HMM (geometric)")
    ax.bar(x + 0.2, dw["hsmm_P(d>=10)"], 0.4, color=COL["lines"][2], label="explicit-duration HMM")
    ax.set_xticks(x)
    ax.set_xticklabels([names.get(int(s), f"S{s}") for s in dw["state"]], rotation=30, ha="right")
    ax.set_ylabel("P(stay $\\geq$ 10 steps)"); ax.legend(frameon=False)
    fig.tight_layout(); save(fig, out, "opt_dwell")


# ---------------------------------------------------------------------------
# Registry: name -> (status, what it needs, description). `make:` in figures.yaml picks
# which ones are built by default. Status says whether a plot is in the paper.
# ---------------------------------------------------------------------------

FINALIZED, OPTIONAL = "FINALIZED", "optional"
PLOTS = {
    "fig1":   (FINALIZED, "hmm",     "HMM modes graph + one failing run under the filter"),
    "fig2":   (FINALIZED, "paired",  "paired AUROC difference vs t"),
    "fig3":   (FINALIZED, "paired",  "all models vs baseline at t_primary (pooled / within)"),
    "table1": (FINALIZED, "metrics", "AUROC table, pooled and within issue (LaTeX)"),
    "auroc_vs_t":          (OPTIONAL, "metrics", "raw AUROC vs t with CI bands"),
    "pooled_vs_within":    (OPTIONAL, "metrics", "pooled vs within-issue AUROC + oracle"),
    "tradeoff":            (OPTIONAL, "metrics", "stopping trade-off at t"),
    "trap_bars":           (OPTIONAL, "hmm",     "success rate if entered per state"),
    "occupancy":           (OPTIONAL, "hmm",     "time in each state, solved vs failed"),
    "emissions":           (OPTIONAL, "hmm",     "emission matrix heatmap"),
    "transitions":         (OPTIONAL, "hmm",     "transition matrix heatmap"),
    "run_lengths":         (OPTIONAL, "runs",    "run length histogram by outcome"),
    "issue_solve_rates":   (OPTIONAL, "runs",    "per-issue solve rate histogram"),
    "coefficients":        (OPTIONAL, "metrics", "largest LR weights of one model"),
    "transition_contrast": (OPTIONAL, "exp02",   "class-conditional HMM transition contrast"),
    "dwell":               (OPTIONAL, "exp02",   "stay-length tails: HMM vs explicit-duration"),
}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--spec", default=ROOT / "configs" / "figures.yaml", type=Path)
    ap.add_argument("--config", default=None, help="pipeline config (default configs/default.yaml)")
    ap.add_argument("--only", nargs="+", choices=list(PLOTS), help="build these plots")
    ap.add_argument("--all", action="store_true", help="build every plot")
    ap.add_argument("--list", action="store_true", help="list the available plots and exit")
    ap.add_argument("--replot", action="store_true", help="only re-draw from the saved CSVs")
    ap.add_argument("--recompute", action="store_true", help="ignore saved CSVs")
    ap.add_argument("--n-boot", type=int, default=None, help="bootstrap resamples (default: config)")
    ap.add_argument("--results-dir", type=Path, default=None, help="default: results/")
    ap.add_argument("--hmm-cache", type=Path, default=None, help="default: models/cache/")
    args = ap.parse_args()

    spec = yaml.safe_load(args.spec.read_text(encoding="utf-8"))
    default = spec.get("make") or [k for k, v in PLOTS.items() if v[0] == FINALIZED]
    if args.list:
        for k, (status, needs, desc) in PLOTS.items():
            mark = "*" if k in default else " "
            print(f" {mark} {k:<20} {status:<10} needs {needs:<8} {desc}")
        print("\n * = built by default (`make:` in figures.yaml)")
        return
    todo = list(PLOTS) if args.all else (args.only or default)

    cfg = load_config(args.config)
    if args.results_dir:
        cfg["paths"]["results"] = args.results_dir
    if spec["mode"] == "test":
        print("NOTE: mode is test; only do this for the final report run.")
    out = ROOT / spec["out_dir"]
    data_dir = out / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    res = Results(spec, cfg, cfg["paths"]["results"])
    n_boot = args.n_boot or cfg["eval"]["n_boot"]
    plt.rcParams.update(STYLE)

    hmm_ready = [False]

    def need_hmm():
        if hmm_ready[0]:
            return
        if args.recompute or not (data_dir / "fig1_emissions.csv").exists():
            if args.replot:
                raise SystemExit("--replot: HMM data missing; run without --replot first")
            compute_fig1(spec, cfg, data_dir, args.hmm_cache)
        hmm_ready[0] = True

    def paired(pairs, name):
        return cached_pairs(res, pairs, data_dir / f"{name}_paired.csv", n_boot,
                            args.recompute, args.replot)

    def fig2():
        plot_fig2(spec, res, paired([(p["a"], p["b"]) for p in spec["fig2"]["pairs"]], "fig2"), out)

    def fig3():
        base = spec["fig3"]["baseline"]
        plot_fig3(spec, res, paired([(base, m) for m in spec["fig3"]["models"] if m != base],
                                    "fig3"), out)

    def table1():
        if not args.replot:  # cheap: always refresh from metrics.csv
            compute_table1(spec, res, data_dir)
        plot_table1(spec, data_dir, out)

    jobs = {
        "fig1": lambda: (need_hmm(), plot_fig1(spec, data_dir, out)),
        "fig2": fig2, "fig3": fig3, "table1": table1,
        "auroc_vs_t": lambda: plot_auroc_vs_t(spec, res, out),
        "pooled_vs_within": lambda: plot_pooled_vs_within(spec, res, out),
        "tradeoff": lambda: plot_tradeoff(spec, res, out),
        "trap_bars": lambda: (need_hmm(), plot_trap_bars(spec, data_dir, out)),
        "occupancy": lambda: (need_hmm(), plot_occupancy(spec, data_dir, out)),
        "emissions": lambda: (need_hmm(), plot_emissions(spec, data_dir, out)),
        "transitions": lambda: (need_hmm(), plot_transitions(spec, data_dir, out)),
        "run_lengths": lambda: plot_run_lengths(spec, cfg, out),
        "issue_solve_rates": lambda: plot_issue_solve_rates(spec, cfg, out),
        "coefficients": lambda: plot_coefficients(spec, res, out),
        "transition_contrast": lambda: plot_transition_contrast(spec, cfg, out),
        "dwell": lambda: plot_dwell(spec, cfg, out),
    }
    failed = []
    for name in todo:
        print(f"{name}  [{PLOTS[name][0]}]")
        try:
            jobs[name]()
        except SystemExit as e:  # missing inputs: report and go on with the other plots
            if not args.all and not args.only:
                raise
            print(f"  skipped: {e}")
            failed.append(name)
    if failed:
        print(f"\nSkipped (inputs missing): {', '.join(failed)}")


if __name__ == "__main__":
    main()
