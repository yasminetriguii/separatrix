"""Draw every figure in docs/figures from the JSON files in results/."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "analyzer"))

from separatrix.fluid import equilibria, separatrix, surge_tolerance  # noqa: E402
from separatrix.model import ServiceParams  # noqa: E402

OUT = ROOT / "docs" / "figures"
BLUE, RED, INK, SOFT, GRID = "#257de0", "#c8371e", "#161513", "#67625b", "#e2ded7"
BASE = ServiceParams(56, 10, 8, 2.0, 3, 0.5)

plt.rcParams.update({
    "font.size": 11, "axes.edgecolor": SOFT, "axes.labelcolor": INK, "text.color": INK,
    "xtick.color": SOFT, "ytick.color": SOFT, "axes.spines.top": False,
    "axes.spines.right": False, "axes.grid": True, "grid.color": GRID, "axes.axisbelow": True,
    "svg.hashsalt": "separatrix", "svg.fonttype": "none",
    "font.family": "sans-serif", "path.simplify_threshold": 0.5, "legend.frameon": False,
    "axes.titleweight": "bold", "axes.titlelocation": "left", "figure.constrained_layout.use": True,
})


def save(figure, name: str) -> None:
    figure.savefig(OUT / f"{name}.svg", metadata={"Date": None, "Creator": None})
    figure.savefig(OUT / f"{name}.pdf", metadata={"Creator": None, "Producer": None,
                                                  "CreationDate": None})
    plt.close(figure)


def phase_portrait(runs) -> None:
    figure, axes = plt.subplots(figsize=(7.4, 4.4))
    curve = separatrix(BASE)
    curve = np.vstack([curve[::12], curve[-1:]])
    saddle = equilibria(BASE).saddle
    axes.fill_betweenx(np.append(curve[:, 1], 0), np.append(curve[:, 0], curve[-1, 0]), 320,
                       color="#f6ddd7", lw=0)
    axes.plot(curve[:, 0], curve[:, 1], color=RED, lw=2)
    shown = {}
    for assessment, document in runs:
        if not assessment["protected"]:
            shown.setdefault(assessment["observed_collapse"], (assessment, document))
    for collapsed, (assessment, document) in shown.items():
        stop = 32
        axes.plot(document["backlog"][:stop], document["orbit"][:stop], lw=1.6, marker="o", ms=3,
                  color=INK if collapsed else BLUE,
                  label=f"{assessment['surge_duration']} s surge, "
                        f"{'collapsed' if collapsed else 'recovered'}")
    axes.plot(*saddle, "o", mfc="white", mec=RED, mew=2, ms=8)
    axes.annotate(f"Saddle ({saddle[0]:.0f}, {saddle[1]:.0f})", saddle, (-10, -14),
                  textcoords="offset points", ha="right")
    axes.text(312, 186, "Never recovers", ha="right", weight="bold")
    axes.set(xlim=(0, 320), ylim=(0, 200), xlabel="Requests in system",
             ylabel="Clients waiting to retry",
             title="The separatrix divides recovery from permanent collapse")
    if shown:
        axes.legend(loc="center left")
    save(figure, "phase_portrait")


def accuracy(rows) -> None:
    figure, (left, right) = plt.subplots(1, 2, figsize=(9.6, 4.1))
    predicted = [row["predicted"] for row in rows]
    simulated = [row["simulated_median"] for row in rows]
    left.plot([0, 11], [0, 11], color=SOFT, lw=1)
    left.plot(simulated, predicted, "o", color=BLUE, ms=7, mec="white")
    left.set(xlim=(0, 11), ylim=(0, 11), xlabel="Simulated limit, s (50% collapse)",
             ylabel="Predicted limit, s", title="Twelve configurations")
    for row in rows:
        ratio = np.array(row["durations"]) / row["predicted"]
        right.plot(ratio, row["collapse_rates"], color=BLUE, lw=1, alpha=0.6)
    right.axvline(1, color=RED, lw=1.5)
    right.text(1.03, 0.04, "Predicted limit", color=INK)
    right.set(xlabel="Surge length / predicted limit", ylabel="Share of runs that collapse",
              title="The transition centres on the prediction")
    save(figure, "accuracy")


def solver_scaling(performance) -> None:
    figure, axes = plt.subplots(figsize=(6.2, 3.8))
    states = np.array([row["states"] for row in performance["markov"]])
    seconds = np.array([row["seconds"] for row in performance["markov"]])
    slope = np.polyfit(np.log(states), np.log(seconds), 1)[0]
    axes.loglog(states, seconds, "o-", color=BLUE, lw=2)
    axes.set(xlabel="States in the Markov chain", ylabel="Solve time, s",
             title=f"Sparse solve time grows as states^{slope:.2f}")
    save(figure, "solver_scaling")


def azure_outcomes(runs) -> None:
    rows = [assessment for assessment, _ in runs if not assessment["protected"]]
    main = [row for row in rows if row["surge_factor"] == 2.0]
    figure, axes = plt.subplots(figsize=(7.4, 3.6))
    tolerance = [row["predicted_tolerance"] for row in main]
    axes.axvspan(min(tolerance), max(tolerance), color="#f6ddd7", lw=0)
    axes.axvline(surge_tolerance(BASE, 2.0), color=RED, lw=1.5)
    for collapsed, colour, marker, name in ((False, BLUE, "o", "Recovered"),
                                            (True, RED, "X", "Collapsed")):
        chosen = [row for row in main if row["observed_collapse"] == collapsed]
        spread = [0.09 * (index % 3 - 1) for index in range(len(chosen))]
        axes.plot([row["surge_duration"] + dx for row, dx in zip(chosen, spread)],
                  [100 * row["tail_goodput_ratio"] for row in chosen], marker, ms=8, mec="white",
                  color=colour, label=name, ls="none")
    axes.text(surge_tolerance(BASE, 2.0) + 0.12, 50, "Predicted limit\n(band: per-run estimates)")
    axes.set(xlabel="Length of a 2x surge, s", ylabel="Goodput in final 15 s, %",
             ylim=(-6, 112), title="Measured outcomes on Azure Container Apps")
    axes.legend(loc="center left")
    save(figure, "azure_outcomes")


def safeguards_timeline(runs) -> None:
    chosen = [(a, d) for a, d in runs if d["config"]["surge_duration"] == 10]
    if not chosen:
        return
    figure, grid = plt.subplots(len(chosen), 1, figsize=(7.4, 1.45 * len(chosen)),
                                sharex=True, sharey=True)
    for axes, (assessment, document) in zip(grid, chosen):
        config = document["config"]
        name = ("Retry budget 20%" if config["retry_budget"] is not None
                else f"Queue limit {config['queue_limit']}" if config["queue_limit"] is not None
                else f"Max wait {config['max_wait']} s" if config["max_wait"] is not None
                else "No safeguard")
        axes.axvspan(15, 25, color="#e7e4df", lw=0)
        axes.plot(document["offered"], color=INK, lw=1.2, label="Offered")
        axes.plot(document["goodput"], color=BLUE, lw=1.6, label="Goodput")
        axes.set_title(name, fontsize=11)
    grid[0].legend(loc="upper left", ncol=2, fontsize=9)
    grid[-1].set(xlabel="Seconds (10 s surge shaded)")
    figure.supylabel("Requests per second", fontsize=11)
    save(figure, "safeguards_azure")


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    benchmarks = json.loads((ROOT / "results" / "benchmarks.json").read_text())
    path = ROOT / "results" / "azure_campaign.json"
    runs = [(row["assessment"], row["document"])
            for row in json.loads(path.read_text())] if path.exists() else []
    phase_portrait(runs)
    accuracy(benchmarks["accuracy"])
    solver_scaling(benchmarks["performance"])
    if runs:
        azure_outcomes(runs)
        safeguards_timeline(runs)


if __name__ == "__main__":
    main()
