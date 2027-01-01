"""Draw the two charts in FINDINGS.md from county totals.

    uv run python analysis/findings_charts.py                          # redraw from the saved totals
    uv run python analysis/findings_charts.py --db out/analysis/land.db  # recount from a database first

The totals live in images/kaufman_totals.json, so the charts can be redrawn
without any parcel data. --db replaces them, and takes a one-county database.
"""

from __future__ import annotations

import argparse
import json
import sqlite3
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

HERE = Path(__file__).resolve().parent
IMAGES = HERE / "images"
TOTALS = IMAGES / "kaufman_totals.json"
BLUE, ORANGE, GRAY = "#257de0", "#f47230", "#c2c2b6"
INK, MUTED, GRID, SURFACE = "#191919", "#666666", "#e7e7e7", "#ffffff"


def count(db: Path) -> dict:
    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    counties = con.execute("SELECT county_name, tax_year, parcels_loaded, is_sample FROM counties").fetchall()
    if len(counties) != 1 or counties[0][3]:
        raise SystemExit("the findings charts need a database with one real county")
    share = {}
    for label, grade, pct in con.execute(
            "SELECT f.factor_label, p.grade, ROUND(100.0 * AVG(s.points / f.max_points), 1) "
            "FROM factor_scores s JOIN factors f USING (factor) JOIN parcels p USING (county_fips, prop_id) "
            "GROUP BY f.factor_label, p.grade"):
        share.setdefault(label, {})[grade] = pct
    sql = next((HERE / "queries").glob("12_*.sql")).read_text(encoding="utf-8")
    kept = {label: n for _, label, n in con.execute(sql)}
    con.close()
    name, year, n, _ = counties[0]
    return {"county": name, "tax_year": year, "parcels": n,
            "pct_of_max_points_by_grade": share, "still_in_top_20_without": kept}


def _frame(title: str, subtitle: str, rows: list[str], height: float):
    fig, ax = plt.subplots(figsize=(8.4, height), facecolor=SURFACE)
    ax.set_facecolor(SURFACE)
    ax.set_yticks(range(len(rows)), rows, fontsize=10)
    ax.set_ylim(len(rows) - 0.4, -0.6)
    ax.tick_params(length=0, colors=MUTED)
    ax.tick_params(axis="y", colors=INK)
    for s in ax.spines.values():
        s.set_visible(False)
    fig.suptitle(title, x=0.02, y=0.975, ha="left", fontsize=13, color=INK, fontweight="bold")
    fig.text(0.02, 1 - 0.45 / height, subtitle, fontsize=9.5, color=MUTED, va="top")
    return fig, ax


def draw_grades(totals: dict, dst: Path) -> None:
    """Share of each factor's points earned by A and C parcels, widest gap first."""
    share = totals["pct_of_max_points_by_grade"]
    rows = sorted(share, key=lambda k: (share[k]["C"] - share[k]["A"], k))
    fig, ax = _frame("Location and growth separate an A from a C",
                     "Average share of each factor's points earned, by grade", rows, 5.2)
    ax.grid(axis="x", color=GRID, lw=0.8)
    ax.set_axisbelow(True)
    for i, k in enumerate(rows):
        a, c = share[k]["A"], share[k]["C"]
        ax.plot([a, c], [i, i], color=GRAY, lw=2, zorder=1)
        gap = 0.13 if abs(a - c) < 2 else 0  # keep both dots visible when they nearly match
        ax.plot(c, i + gap, "o", ms=9, color=ORANGE, mec=SURFACE, mew=1.5, label="C parcels" if i == 0 else None)
        ax.plot(a, i - gap, "o", ms=9, color=BLUE, mec=SURFACE, mew=1.5, label="A parcels" if i == 0 else None)
        if abs(a - c) >= 15:  # label only the gaps the chart is about
            for v, side in ((a, 1 if a > c else -1), (c, 1 if c > a else -1)):
                ax.text(v + side * 1.8, i, f"{v:.0f}%", va="center", ha="left" if side > 0 else "right",
                        fontsize=9, color=MUTED)
    ax.set_xlim(-7, 107)
    ax.set_xticks(range(0, 101, 25), [f"{v}%" for v in range(0, 101, 25)], fontsize=9)
    fig.legend(*[list(reversed(x)) for x in ax.get_legend_handles_labels()], loc="upper left",
               bbox_to_anchor=(0.01, 1 - 0.62 / 5.2), ncol=2, frameon=False, fontsize=9.5, labelcolor=MUTED)
    fig.tight_layout(rect=(0, 0, 1, 1 - 0.8 / 5.2))
    fig.savefig(dst, dpi=180, facecolor=SURFACE)
    plt.close(fig)


def draw_top_20(totals: dict, dst: Path) -> None:
    """How many of the top 20 stay when one factor is taken out."""
    kept = totals["still_in_top_20_without"]
    rows = sorted(kept, key=lambda k: (kept[k], k))
    fig, ax = _frame("The top 20 leans on two factors",
                     "How many of the top 20 parcels stay there when one factor is taken out", rows, 4.4)
    low = min(kept.values())
    for i, k in enumerate(rows):
        ax.barh(i, kept[k], height=0.55, color=BLUE if kept[k] == low else GRAY)
        ax.text(kept[k] + 0.25, i, str(kept[k]), va="center", fontsize=10, color=INK)
    ax.set_xlim(0, 21.5)
    ax.set_xticks([])
    fig.tight_layout(rect=(0, 0, 1, 1 - 0.5 / 4.4))
    fig.savefig(dst, dpi=180, facecolor=SURFACE)
    plt.close(fig)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--db", type=Path)
    a = ap.parse_args()
    if a.db:
        TOTALS.write_text(json.dumps(count(a.db), indent=2) + "\n", encoding="utf-8", newline="\n")
    totals = json.loads(TOTALS.read_text(encoding="utf-8"))
    with plt.style.context("default"):
        draw_grades(totals, IMAGES / "factor-points-by-grade.png")
        draw_top_20(totals, IMAGES / "top-20-without-a-factor.png")
    print(f"wrote 2 charts for {totals['county']} to {IMAGES}")


if __name__ == "__main__":
    main()
