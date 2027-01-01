"""Draw outcomes.png from results.json: how well each measure picked land that became lots."""

import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

HERE = Path(__file__).resolve().parent
ROWS = [("Full 100-point score (main test)", ("main",)),
        ("Closeness to a city alone", ("rivals", "near_city")),
        ("Population growth alone", ("factors", "s_growth")),
        ("Every factor weighted equally", ("rivals", "equal"))]
COLORS = {"Kaufman": "#257de0", "Johnston": "#eb6834", "Buncombe": "#1baf7a"}
INK, MUTED, GRID, SURFACE = "#191919", "#666666", "#e1e0d9", "#ffffff"


def clean(ax, grid):
    ax.set_facecolor(SURFACE)
    ax.grid(axis=grid, color=GRID, lw=0.8)
    ax.set_axisbelow(True)
    ax.tick_params(length=0, colors=MUTED)
    ax.tick_params(axis="y", colors=INK)
    for s in ax.spines.values():
        s.set_visible(False)


def outcome_chart(results):
    fig, ax = plt.subplots(figsize=(8.4, 4.8), facecolor=SURFACE)
    clean(ax, "x")
    step = 0.24
    for k, r in enumerate(results):
        for i, (_, path) in enumerate(ROWS):
            v = r
            for p in path:
                v = v[p]
            v = [100 * x for x in v]
            y, c = i + (k - (len(results) - 1) / 2) * step, COLORS[r["county"]]
            ax.plot(v[1:], [y, y], color=c, lw=2, solid_capstyle="round")
            ax.plot(v[0], y, "o", ms=8, color=c, mec=SURFACE, mew=1.5,
                    label=f"{r['county']} County" if i == 0 else None)
            ax.text(v[2] + 0.8, y, f"{v[0]:.0f}%", va="center", fontsize=9, color=MUTED)
    ax.axvline(50, color=MUTED, lw=1, zorder=0)
    ax.set_yticks(range(len(ROWS)), [n for n, _ in ROWS], fontsize=10)
    ax.invert_yaxis()
    ax.set_xlim(30, 100)
    ax.set_xticks(range(30, 101, 10), [f"{x}%" for x in range(30, 101, 10)])
    ax.set_xlabel("Chance that land later split into lots outscored land that wasn't (50% = coin flip).\n"
                  "Lines show the 95% range.", fontsize=9, color=MUTED)
    fig.suptitle("How well each measure picked land that became lots", x=0.02, ha="left",
                 fontsize=13, color=INK, fontweight="bold")
    fig.legend(loc="upper left", bbox_to_anchor=(0.01, 0.935), ncol=3, frameon=False,
               fontsize=9.5, labelcolor=MUTED)
    fig.tight_layout(rect=(0, 0, 1, 0.9))
    fig.savefig(HERE / "outcomes.png", dpi=180, facecolor=SURFACE)


def main():
    with plt.style.context("default"):
        outcome_chart(json.loads((HERE / "results.json").read_text(encoding="utf-8")))


if __name__ == "__main__":
    main()
