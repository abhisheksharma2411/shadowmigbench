"""Regenerate every figure from results/. No number is typed in here."""

from __future__ import annotations

import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt

ROOT = Path(__file__).resolve().parents[1]
RESULTS = ROOT / "results"
HERE = Path(__file__).resolve().parent

INK, WARM, LEAF, SAND = "#1b4965", "#c1666b", "#5f8a68", "#d4a253"

plt.rcParams.update({
    "font.size": 8.5, "axes.grid": True, "grid.alpha": 0.25,
    "axes.spines.top": False, "axes.spines.right": False,
    "figure.dpi": 200, "savefig.bbox": "tight",
})


def load(name):
    p = RESULTS / name
    if not p.exists():
        print(f"  skip: {name} not found")
        return None
    return json.loads(p.read_text())


def fig_comparators() -> None:
    d = load("e1_comparators.json")
    if not d:
        return
    order = ["naive", "abstraction", "contract"]
    labels = ["raw diff\n(what teams do)", "+ declared\nabstraction", "+ catch-up test\n(contract)"]
    t = d["totals"]
    prec = [100 * t[k]["precision"] for k in order]
    fp = [t[k]["fp"] for k in order]

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(7.0, 2.7))
    ax1.bar(range(3), prec, color=[WARM, SAND, INK], width=0.6)
    for i, v in enumerate(prec):
        ax1.text(i, v + 2, f"{v:.1f}%", ha="center", fontsize=8)
    ax1.set_xticks(range(3))
    ax1.set_xticklabels(labels, fontsize=7.5)
    ax1.set_ylabel("precision (%)")
    ax1.set_ylim(0, 112)
    ax1.set_title("Precision against ground truth", fontsize=9)

    ax2.bar(range(3), fp, color=[WARM, SAND, INK], width=0.6)
    for i, v in enumerate(fp):
        ax2.text(i, v + max(fp) * 0.02, str(v), ha="center", fontsize=8)
    ax2.set_xticks(range(3))
    ax2.set_xticklabels(labels, fontsize=7.5)
    ax2.set_ylabel("false alarms")
    ax2.set_title("Orders reported that were never wrong", fontsize=9)
    fig.savefig(HERE / "fig1_comparators.pdf")
    plt.close(fig)
    print("  fig1_comparators.pdf")


def fig_bound() -> None:
    d = load("e2_bound.json")
    if not d:
        return
    sweep = d["sweep"]
    xs = [max(1, r["bound"]) for r in sweep]
    fig, ax = plt.subplots(figsize=(3.7, 2.8))
    ax.plot(xs, [100 * r["precision"] for r in sweep], color=INK, marker="o",
            ms=3.4, lw=1.8, label="precision")
    ax.plot(xs, [100 * r["recall"] for r in sweep], color=LEAF, marker="^",
            ms=3.2, lw=1.4, ls="--", label="recall")
    ax.set_xscale("log")
    ax.set_ylim(-4, 108)
    ax.set_xlabel("convergence bound (ticks, log scale)")
    ax.set_ylabel("%")
    ax.set_title("The bound does not decide correctness", fontsize=9)
    ax2 = ax.twinx()
    ax2.plot(xs, [r["lagging_keys"] for r in sweep], color=SAND, marker="s",
             ms=3.0, lw=1.3, label="keys reported lagging")
    ax2.set_ylabel("keys reported lagging", color=SAND)
    ax2.tick_params(axis="y", labelcolor=SAND)
    ax2.grid(False)
    h1, l1 = ax.get_legend_handles_labels()
    h2, l2 = ax2.get_legend_handles_labels()
    ax.legend(h1 + h2, l1 + l2, frameon=False, fontsize=7, loc="center left")
    fig.savefig(HERE / "fig2_bound.pdf")
    plt.close(fig)
    print("  fig2_bound.pdf")


def fig_coverage() -> None:
    d = load("e4_effects.json")
    if not d:
        return
    cov = d["coverage"]
    defects = sorted(k for k, v in d["per_candidate"].items() if v["is_defective"])
    checks = ["state", "effect", "emitted"]
    names = ["state", "effect", "emission"]

    fig, ax = plt.subplots(figsize=(4.3, 3.0))
    for ci, check in enumerate(checks):
        caught = set(cov[check]["caught"])
        for di, defect in enumerate(defects):
            ax.scatter(ci, di, s=64, marker="s",
                       color=INK if defect in caught else "#e8e8e8",
                       edgecolors="#bbb", linewidths=0.4)
    ax.set_xticks(range(len(checks)))
    ax.set_xticklabels(names, fontsize=8)
    ax.set_yticks(range(len(defects)))
    ax.set_yticklabels([d_.replace("_", " ") for d_ in defects], fontsize=7)
    ax.invert_yaxis()
    ax.set_xlim(-0.6, len(checks) - 0.4)
    ax.grid(False)
    ax.set_title("No single check covers the defects", fontsize=9)
    fig.savefig(HERE / "fig3_coverage.pdf")
    plt.close(fig)
    print("  fig3_coverage.pdf")


def fig_manifest() -> None:
    d = load("e6_manifest.json")
    if not d:
        return
    items = [(k, v) for k, v in d["per_defect"].items()
             if v["min_commands_on_key_before_visible"] > 0]
    items.sort(key=lambda kv: kv[1]["min_commands_on_key_before_visible"])
    fig, ax = plt.subplots(figsize=(4.3, 2.9))
    ys = range(len(items))
    ax.barh(list(ys), [v["min_commands_on_key_before_visible"] for _, v in items],
            color=INK, height=0.6)
    for i, (_, v) in enumerate(items):
        ax.text(v["min_commands_on_key_before_visible"] + 0.06, i,
                f"{100 * v['share_of_orders_affected']:.0f}% of orders",
                va="center", fontsize=6.8, color="#555")
    ax.set_yticks(list(ys))
    ax.set_yticklabels([k.replace("_", " ") for k, _ in items], fontsize=7)
    ax.invert_yaxis()
    ax.set_xlabel("commands on one key before any difference appears")
    ax.set_xlim(0, max(v["min_commands_on_key_before_visible"] for _, v in items) + 2.2)
    ax.set_title("These defects need a history", fontsize=9)
    fig.savefig(HERE / "fig4_manifest.pdf")
    plt.close(fig)
    print("  fig4_manifest.pdf")


def main() -> None:
    print("regenerating figures from results/")
    fig_comparators()
    fig_bound()
    fig_coverage()
    fig_manifest()


if __name__ == "__main__":
    main()
