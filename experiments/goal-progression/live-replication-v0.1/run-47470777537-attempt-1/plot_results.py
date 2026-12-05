"""Render the frozen replication summary; no inference or API calls here."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.ticker import PercentFormatter, FuncFormatter


def render(summary_path, output_stem):
    summary = json.loads(summary_path.read_text(encoding="utf-8"))
    analysis = summary["analysis"]
    execution_path = summary_path.with_name("execution.json")
    execution = json.loads(execution_path.read_text()) if execution_path.exists() else {}
    source_label = f"GitHub run {execution.get('github_run_id', 'unreported')} / attempt {execution.get('github_run_attempt', 'unreported')}"
    arms = ("F", "full_off", "scoped_off")
    labels = ("Free baseline", "Full action advice", "Stage-scoped advice")
    colors = ("#526579", "#3974B6", "#D66B29")
    plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 10,
                         "axes.spines.top": False, "axes.spines.right": False,
                         "svg.hashsalt": "hiergoal-replication-v01"})
    fig = plt.figure(figsize=(11.5, 8.0), layout="constrained")
    grid = fig.add_gridspec(2, 2, height_ratios=(1.0, 1.12))
    for column, (key, title) in enumerate((("primary", "Allocation: 128 primary task blocks"),
                                          ("artifact_descriptive", "Artifact: 32 descriptive task blocks"))):
        ax = fig.add_subplot(grid[0, column])
        section = analysis[key]
        total = section["expected_task_blocks"]
        for index, (arm, label, color) in enumerate(zip(arms, labels, colors)):
            outcomes = section["arms"][arm]["outcomes"]
            successes = outcomes.get("PASS", 0)
            unresolved = sum(value for name, value in outcomes.items() if name not in ("PASS", "FAIL"))
            ax.barh(index, successes / total, color=color, height=.55)
            note = f"{successes}/{total} ({successes / total:.1%})"
            if unresolved:
                note += f"; {unresolved} unresolved"
            ax.text(min(successes / total + .025, .70), index, note, va="center", fontsize=9,
                    bbox={"facecolor": "white", "alpha": .85, "edgecolor": "none", "pad": 1})
        ax.set_yticks(range(3), labels)
        ax.invert_yaxis()
        ax.set_xlim(0, 1.0)
        ax.xaxis.set_major_formatter(PercentFormatter(1))
        ax.set_title(title, loc="left", fontweight="bold", fontsize=11)
        ax.set_xlabel("Observed successes / all assigned blocks")
        ax.grid(axis="x", alpha=.16)
        ax.set_axisbelow(True)
    ax = fig.add_subplot(grid[1, :])
    comparisons = analysis["primary"]["comparisons"]
    values = []
    for index, (key, label) in enumerate((("scoped_off-full_off", "Scoped minus full advice"),
                                         ("scoped_off-F", "Scoped minus free baseline"))):
        comparison = comparisons[key]
        difference = comparison["risk_difference"]
        interval = comparison["risk_difference_interval"]
        if difference is None or interval is None:
            ax.text(0, index, "Inference withheld: incomplete primary evidence", va="center")
            continue
        lo, hi = interval["lower"], interval["upper"]
        values.extend((lo, hi))
        ax.errorbar(difference, index, xerr=[[difference - lo], [hi - difference]], fmt="o",
                    color="#D66B29", capsize=6, linewidth=2, markersize=7)
        ax.annotate(f"{difference * 100:+.2f} pp  [{lo * 100:+.2f}, {hi * 100:+.2f}]\n"
                    f"paired wins/losses: {comparison['wins']}/{comparison['losses']}; "
                    f"one-sided exact p={comparison['one_sided_exact_p']:.7g}",
                    (difference, index), xytext=(0, -32), textcoords="offset points",
                    ha="center", fontsize=9)
    ax.axvline(0, color="#333333", linewidth=1)
    ax.axvline(.15, color="#7C3B80", linestyle="--", linewidth=1.5, label="15 pp practical criterion")
    ax.set_xlim(min(-.10, min(values, default=0) - .075), max(.25, max(values, default=.15) + .075))
    ax.set_yticks(range(2), ("Scoped minus full advice", "Scoped minus free baseline"))
    ax.set_ylim(1.65, -.45)
    ax.xaxis.set_major_formatter(FuncFormatter(lambda value, position: f"{value * 100:.0f}"))
    ax.set_xlabel("Paired success-probability difference (percentage points)")
    ax.set_title("Primary paired contrasts — conservative intervals with joint coverage at least 95%",
                 loc="left", fontweight="bold", fontsize=11)
    ax.grid(axis="x", alpha=.16)
    ax.legend(loc="upper right", frameon=False, fontsize=9)
    fig.suptitle("Stage-scoped advice under a fixed resource budget\n"
                 f"Frozen primary decision: {analysis['primary_decision']}",
                 x=.02, ha="left", fontsize=16, fontweight="bold")
    fig.supxlabel("gpt-6-luna / low · 10 logical calls · 30,000 observed tokens · 30 ticks · all hierarchical gates OFF\n"
                  "4 case processes after one counted solo block; provider hardware, clock and internal batching unobserved.\n"
                  "Bars are descriptive. PASS requires two positive exact tests and two observed gains of at least 15 pp;\n"
                  "it does not certify true gains of 15 pp. Allocation and artifact outcomes are not pooled.\n"
                  + source_label,
                  fontsize=8, color="#454545")
    output_stem.parent.mkdir(parents=True, exist_ok=True)
    for extension in ("png", "svg"):
        path = output_stem.with_suffix("." + extension)
        kwargs = {"metadata": {"Date": None}} if extension == "svg" else {}
        fig.savefig(path, dpi=200, **kwargs)
    svg_path = output_stem.with_suffix('.svg')
    svg_path.write_text('\n'.join(line.rstrip() for line in svg_path.read_text().splitlines()) + '\n')
    plt.close(fig)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--summary", type=Path, required=True)
    parser.add_argument("--output-stem", type=Path, required=True)
    args = parser.parse_args()
    render(args.summary, args.output_stem)
