"""Draw chart.png from results.json: how closely each measure followed real sale prices."""

import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

HERE = Path(__file__).resolve().parent
ROWS = [("County value per acre", ("rivals", "value_per_acre")),
        ("Land score (the main test)", ("main",)),
        ("Land score, equal weights", ("rivals", "equal")),
        ("Closeness to a city alone", ("rivals", "near_city")),
        ("Full 100-point score", ("rivals", "score")),
        ("Value factor alone", ("factors", "s_value"))]
COLORS = {"Johnston": "#257de0", "Buncombe": "#eb6834"}
INK, MUTED, GRID, SURFACE = "#191919", "#666666", "#e1e0d9", "#ffffff"


def main():
    results = json.loads((HERE / "results.json").read_text(encoding="utf-8"))
    with plt.style.context("default"):
        fig, ax = plt.subplots(figsize=(8.4, 4.6), facecolor=SURFACE)
        ax.set_facecolor(SURFACE)
        for r, shift in zip(results, (-0.16, 0.16)):
            for i, (_, path) in enumerate(ROWS):
                v = r
                for k in path:
                    v = v[k]
                y, c = i + shift, COLORS[r["county"]]
                ax.plot(v[1:], [y, y], color=c, lw=2, solid_capstyle="round")
                ax.plot(v[0], y, "o", ms=8, color=c, mec=SURFACE, mew=1.5,
                        label=f"{r['county']} County" if i == 0 else None)
                ax.text(v[2] + 0.025, y, f"{v[0] + 0:.2f}".replace("-", "\u2212"), va="center", fontsize=9, color=MUTED)
        ax.axvline(0, color=MUTED, lw=1, zorder=0)
        ax.set_yticks(range(len(ROWS)), [n for n, _ in ROWS], fontsize=10, color=INK)
        ax.invert_yaxis()
        ax.set_xlim(-0.8, 1)
        ax.set_xlabel("Rank correlation with sale price per acre (0 = no link). Lines show the 95% range.",
                      fontsize=9, color=MUTED)
        ax.grid(axis="x", color=GRID, lw=0.8)
        ax.set_axisbelow(True)
        ax.tick_params(length=0, colors=MUTED)
        ax.tick_params(axis="y", colors=INK)
        for s in ax.spines.values():
            s.set_visible(False)
        fig.suptitle("The score followed real land prices weakly at best", x=0.02, ha="left",
                     fontsize=13, color=INK, fontweight="bold")
        fig.legend(loc="upper left", bbox_to_anchor=(0.01, 0.935), ncol=2, frameon=False,
                   fontsize=9.5, labelcolor=MUTED)
        fig.tight_layout(rect=(0, 0, 1, 0.9))
        fig.savefig(HERE / "chart.png", dpi=180, facecolor=SURFACE)


if __name__ == "__main__":
    main()
