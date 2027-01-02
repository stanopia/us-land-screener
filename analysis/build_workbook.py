"""Build the Excel workbook from the SQLite database: clean tables, no pivots.

    uv run --with openpyxl python analysis/build_workbook.py

Reads out/analysis/land.db, so it can only hold what build_db.py let in.
openpyxl is supplied by --with; it is not a dependency of the screener.
"""

from __future__ import annotations

import argparse
import sqlite3
from pathlib import Path

from build_db import ACCOUNT_ID, PARCEL_COLUMNS
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.table import Table, TableStyleInfo

FONT = "Arial"
MONEY = "$#,##0"
FORMATS = {
    "mkt_value": MONEY, "value_per_acre": MONEY, "comp_median_vpa": MONEY, "offer_low": MONEY,
    "offer_high": MONEY, "remaining": "#,##0", "removed": "#,##0", "score": "0.00",
    "points": "0.00", "share_of_max": "0.0%", "gis_acres": "0.00", "value_ratio": "0.00",
}
# columns left out of the workbook when the whole column is empty
DROP_IF_EMPTY = {"lat", "lon", "land_use_check", "last_deed_date", "deed_age_band"}
# sheet -> (Excel table name, query, what one row is)
SHEETS = {
    "Parcels": ("tblParcels",
                "SELECT c.county_name, CASE WHEN p.gis_acres < 25 THEN '1. 10 to 25 acres' "
                "WHEN p.gis_acres < 50 THEN '2. 25 to 50 acres' "
                "WHEN p.gis_acres < 100 THEN '3. 50 to 100 acres' "
                "ELSE '4. 100 to 200 acres' END AS size_band, p.*, k.land_use_check, k.last_deed_date, "
                "CASE WHEN k.prop_id IS NULL THEN NULL "
                "WHEN k.last_deed_date IS NULL THEN '6. No deed date' "
                "WHEN k.last_deed_date >= c.tax_year || '-01-01' THEN '1. After the tax date' "
                "WHEN k.last_deed_date >= (c.tax_year - 5) || '-01-01' THEN '2. Up to 5 years' "
                "WHEN k.last_deed_date >= (c.tax_year - 10) || '-01-01' THEN '3. 5 to 10 years' "
                "WHEN k.last_deed_date >= (c.tax_year - 20) || '-01-01' THEN '4. 10 to 20 years' "
                "ELSE '5. Over 20 years' END AS deed_age_band "
                "FROM parcels p JOIN counties c USING (county_fips) "
                "LEFT JOIN parcel_checks k USING (county_fips, prop_id) "
                "ORDER BY p.county_fips, p.rank", "one parcel"),
    "Factor scores": ("tblFactors",
                      "SELECT c.county_name, s.county_fips, s.prop_id, p.grade, f.factor_label, "
                      "s.points, f.max_points, s.points / f.max_points AS share_of_max "
                      "FROM factor_scores s JOIN factors f USING (factor) "
                      "JOIN parcels p USING (county_fips, prop_id) JOIN counties c USING (county_fips) "
                      "ORDER BY s.county_fips, p.rank, f.max_points DESC, f.factor",
                      "one parcel and one of the ten score factors"),
    "Flags": ("tblFlags",
              "SELECT c.county_name, x.county_fips, x.prop_id, p.grade, x.flag "
              "FROM parcel_flags x JOIN parcels p USING (county_fips, prop_id) "
              "JOIN counties c USING (county_fips) ORDER BY x.county_fips, p.rank, x.flag",
              "one parcel and one data warning on it"),
    "Funnel": ("tblFunnel",
               "SELECT c.county_name, f.step || '. ' || f.stage_label AS step_label, f.* FROM funnel f JOIN counties c USING (county_fips) "
               "ORDER BY f.county_fips, f.step", "one screening step in one county"),
}


def add_table(ws, name: str, cols: list[str], rows: list[tuple]) -> None:
    ws.append(cols)
    for r in rows:
        ws.append(r)
    ref = f"A1:{get_column_letter(len(cols))}{len(rows) + 1}"
    table = Table(displayName=name, ref=ref)
    table.tableStyleInfo = TableStyleInfo(name="TableStyleMedium2", showRowStripes=True)
    ws.add_table(table)
    ws.freeze_panes = "A2"
    for i, col in enumerate(cols, 1):
        cells = [c for (c,) in ws.iter_rows(min_row=1, min_col=i, max_col=i)]
        longest = max(len(str(c.value)) for c in cells[:200] if c.value is not None)
        ws.column_dimensions[get_column_letter(i)].width = min(max(longest, len(col) + 3) + 2, 34)
        for c in cells[1:]:
            c.font = Font(name=FONT, size=10)
            c.number_format = FORMATS.get(col, "General")
        cells[0].font = Font(name=FONT, size=10, bold=True, color="FFFFFF")
        cells[0].fill = PatternFill("solid", fgColor="1F4E78")  # visible in Numbers and Sheets too


def build(db: Path, xlsx: Path) -> None:
    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    counties = con.execute("SELECT county_name, tax_year, parcels_loaded, parcels_scored, is_sample "
                           "FROM counties ORDER BY county_fips").fetchall()
    wb = Workbook()
    about = wb.active
    about.title = "About"
    counts = {}
    for sheet, (table, sql, _) in SHEETS.items():
        cur = con.execute(sql)
        cols, rows = [d[0] for d in cur.description], cur.fetchall()
        if "inside_city" in cols:
            i = cols.index("inside_city")
            rows = [(*r[:i], {1: "Yes", 0: "No"}.get(r[i]), *r[i + 1:]) for r in rows]
        # so no empty pivot fields
        keep = [i for i, c in enumerate(cols) if c not in DROP_IF_EMPTY or any(r[i] is not None for r in rows)]
        if "account_id" in cols:  # only worth a column where some shapes share an ID
            a, p = cols.index("account_id"), cols.index("prop_id")
            shared_ids = any(r[a] != r[p] for r in rows)
            keep = [i for i in keep if i != a or shared_ids]
        add_table(wb.create_sheet(sheet), table, [cols[i] for i in keep],
                  [tuple(r[i] for i in keep) for r in rows])
        counts[sheet] = len(rows)
    glossary = [("Parcels", c, m) for c, (_, m) in PARCEL_COLUMNS.items()]
    glossary = [(s, c, "Yes = inside city limits, No = outside" if c == "inside_city" else m)
                for s, c, m in glossary if c not in ("lat", "lon")]
    if shared_ids:
        glossary.append(("Parcels", "account_id", ACCOUNT_ID))
    if con.execute("SELECT COUNT(*) FROM parcel_checks").fetchone()[0]:
        glossary += [
            ("Parcels", "land_use_check", "Land use compared with the county's own roll: confirmed = vacant or farm, "
             "review = the county lists buildings or another use, not_in_roll = not found. Doesn't affect the score"),
            ("Parcels", "last_deed_date", "Date of the last recorded deed. Not always a sale"),
            ("Parcels", "deed_age_band", "Time from last_deed_date to January 1 of the tax year")]
    glossary.insert(0, ("Parcels", "size_band", "gis_acres grouped into four bands"))
    glossary += [("Factor scores", "share_of_max", "points / max_points, so factors with different maximums compare fairly"),
                 ("Funnel", "remaining", "Parcels left after this step"),
                 ("Funnel", "removed", "Parcels this step took out")]
    glossary += [("Flags", f, m or "No description yet") for f, m in con.execute("SELECT * FROM flag_meanings")]
    add_table(wb.create_sheet("Glossary"), "tblGlossary", ["sheet", "name", "meaning"], glossary)
    con.close()
    g = wb["Glossary"]
    g.column_dimensions["C"].width = 100
    for (c,) in g.iter_rows(min_row=2, min_col=3, max_col=3):
        c.alignment = Alignment(wrap_text=True, vertical="top")

    sample = any(c[4] for c in counties)
    lines = [("Land screener workbook", "title")]
    if sample:
        lines.append(("MADE-UP SAMPLE DATA. For practice only. Do not quote these numbers.", "warn"))
    lines += [("Scores are screening leads, not appraisals. No owner names or addresses are included.", ""),
              ("", ""), ("Counties", "head")]
    for name, year, loaded, scored, _ in counties:
        gap = "" if loaded == scored else f" (only {loaded:,} of {scored:,} scored parcels are here)"
        lines.append((f"{name}: {loaded:,} parcels, tax year {year}{gap}", ""))
    lines += [("", ""), ("Sheets", "head")]
    lines += [(f"{s}: {counts[s]:,} rows, each row is {what}. Table name: {t}", "")
              for s, (t, _, what) in SHEETS.items()]
    lines += [("Glossary: what each column and flag means", ""), ("", ""), ("How to use it", "head"),
              ("Click any cell in a table, then Insert > PivotTable. Put each pivot on its own new sheet.", ""),
              ("Leave the data sheets as they are, so your pivots can be rebuilt from fresh data.", ""),
              ("A blank cell means the data is missing. It does not mean zero.", "")]
    fonts = {"title": Font(name=FONT, size=16, bold=True), "head": Font(name=FONT, size=11, bold=True),
             "warn": Font(name=FONT, size=12, bold=True, color="9C0006"), "": Font(name=FONT, size=10)}
    for i, (text, kind) in enumerate(lines, 1):
        about.cell(i, 1, text or None).font = fonts[kind]
        if kind == "warn":
            about.cell(i, 1).fill = PatternFill("solid", fgColor="FFC7CE")
    about.column_dimensions["A"].width = 105
    about.sheet_view.showGridLines = False
    xlsx.parent.mkdir(parents=True, exist_ok=True)
    wb.save(xlsx)
    print(f"wrote {xlsx}: " + ", ".join(f"{s} {n}" for s, n in counts.items()))


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--db", type=Path, default=Path("out/analysis/land.db"))
    ap.add_argument("--xlsx", type=Path, default=Path("out/analysis/land.xlsx"))
    a = ap.parse_args()
    if not a.db.exists():
        ap.error(f"{a.db} not found; run build_db.py first")
    build(a.db, a.xlsx)


if __name__ == "__main__":
    main()
