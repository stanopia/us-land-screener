"""Add the pivot tables to the workbook, using LibreOffice.

    soffice --headless --accept="socket,host=localhost,port=2002;urp;" &
    python3 analysis/add_pivots.py out/analysis/land.xlsx out/analysis/land_pivots.xlsx

Needs LibreOffice and the Python that comes with it (for `uno`), because no
Python package in this project can write real pivot tables.
"""

from __future__ import annotations

import re
import sys
import zipfile
from pathlib import Path

import uno
from com.sun.star.awt import Rectangle
from com.sun.star.beans import PropertyValue
from com.sun.star.drawing.FillStyle import NONE
from com.sun.star.sheet import DataPilotFieldReference
from com.sun.star.sheet.DataPilotFieldOrientation import COLUMN, DATA, PAGE, ROW
from com.sun.star.sheet.DataPilotFieldReferenceType import ROW_PERCENTAGE
from com.sun.star.sheet.GeneralFunction import AVERAGE, COUNT, SUM
from com.sun.star.table import CellRangeAddress

TOP = 5  # first pivot row (0-based), below the title and note
# sheet, source sheet, title, note, row field, column field, [(value field, name, function, format, % of row)], chart
PIVOTS = [
    ("Pivot A - City", "Parcels", "Grades by nearest city",
     "Share of each city's parcels that got each grade. Small cities swing a lot, so check pivot A2 for counts.",
     "nearest_city", "grade", [("prop_id", "Share of parcels", COUNT, "0.0%", True)], None),
    ("Pivot A2 - City counts", "Parcels", "Parcels by nearest city and grade", "Number of parcels.",
     "nearest_city", "grade", [("prop_id", "Parcels", COUNT, "#,##0", False)], None),
    ("Pivot B - Size", "Parcels", "Average score by parcel size", "Scores run from 0 to 100.",
     "size_band", None, [("score", "Average score", AVERAGE, "0.0", False)], "column"),
    ("Pivot C - Factors", "Factor scores", "Factor strength by grade",
     "Average share of the maximum points. 100% means every parcel got full points on that factor.",
     "factor_label", "grade", [("share_of_max", "Average share of maximum", AVERAGE, "0%", False)], None),
    ("Pivot D - Warnings", "Flags", "Data warnings by grade",
     "Number of parcels with each warning. no_acq_date is on every parcel by design. See the Glossary.",
     "flag", "grade", [("prop_id", "Parcels", COUNT, "#,##0", False)], None),
    ("Pivot E - Funnel", "Funnel", "Parcels left after each screening step",
     "Pick one county at a time in the filter.",
     "step_label", None, [("remaining", "Parcels left", SUM, "#,##0", False)], "bar"),
    ("Pivot F - Land use check", "Parcels", "Land use checked against the county's roll",
     "Number of parcels. The checks don't change any score or grade.",
     "land_use_check", "grade", [("prop_id", "Parcels", COUNT, "#,##0", False)], None),
    ("Pivot G - Last deed", "Parcels", "Time since the last deed, by grade",
     "Number of parcels, counted to January 1 of the tax year. A deed is not always a sale.",
     "deed_age_band", "grade", [("prop_id", "Parcels", COUNT, "#,##0", False)], None),
]


def prop(name, value):
    p = PropertyValue()
    p.Name, p.Value = name, value
    return p


def used_range(sheet):
    cur = sheet.createCursor()
    cur.gotoEndOfUsedArea(False)
    a = CellRangeAddress()
    a.Sheet = sheet.RangeAddress.Sheet
    a.EndColumn, a.EndRow = cur.RangeAddress.EndColumn, cur.RangeAddress.EndRow
    return a


def number_format(doc, code):
    loc = uno.createUnoStruct("com.sun.star.lang.Locale", "en", "US", "")
    key = doc.NumberFormats.queryKey(code, loc, False)
    return key if key != -1 else doc.NumberFormats.addNew(code, loc)


def add_pivot(doc, pos, spec, sample):
    name, source, title, note, row, col, values, chart = spec
    doc.Sheets.insertNewByName(name, pos)
    sh = doc.Sheets.getByName(name)
    tables = sh.getDataPilotTables()
    d = tables.createDataPilotDescriptor()
    d.setSourceRange(used_range(doc.Sheets.getByName(source)))
    fields = d.getDataPilotFields()
    fields.getByName("county_name").Orientation = PAGE
    fields.getByName(row).Orientation = ROW
    if col:
        fields.getByName(col).Orientation = COLUMN
    for field, _, func, _, pct in values:
        f = fields.getByName(field)
        f.Orientation, f.Function = DATA, func
        if pct:
            ref = DataPilotFieldReference()
            ref.ReferenceType = ROW_PERCENTAGE
            f.Reference = ref
    if source != "Parcels":  # rows overlap (steps, factors, warnings), so a bottom total misleads
        d.RowGrand = False  # LibreOffice's name for the total row at the bottom
    d.ShowFilterButton = False
    at = sh.getCellByPosition(0, TOP).CellAddress
    tables.insertNewByName(name.split(" - ")[0].replace(" ", ""), at, d)
    out = tables.getByIndex(0).OutputRange
    for r in range(out.StartRow, out.EndRow + 1):
        for c in range(out.StartColumn + 1, out.EndColumn + 1):
            cell = sh.getCellByPosition(c, r)
            cell.NumberFormat = number_format(doc, values[0][3])
            if col and r > out.StartRow + 3 and cell.Type.value == "EMPTY":
                cell.Value = 0  # no parcels in this combination, so a true zero

    sh.getCellRangeByPosition(0, 0, 12, out.EndRow + 1).CharFontName = "Arial"
    sh.getCellRangeByPosition(0, 0, 12, out.EndRow + 1).CharHeight = 10
    for r, text in enumerate((title, note)):
        sh.getCellByPosition(0, r).String = text
    sh.getCellByPosition(0, 0).CharHeight, sh.getCellByPosition(0, 0).CharWeight = 14, 150
    if sample:  # repeat the warning, because a pivot can be copied or screenshotted on its own
        cell = sh.getCellByPosition(0, 2)
        cell.String, cell.CharWeight, cell.CharColor = sample, 150, 0x9C0006
    sh.Columns.getByIndex(0).Width = 6500
    for c in range(1, out.EndColumn + 1):
        sh.Columns.getByIndex(c).Width = 3300
    if chart:
        # data rows only: skip the header row, and the total row if there is one
        last = out.EndRow - (1 if d.RowGrand else 0)
        area = sh.getCellRangeByPosition(0, out.StartRow, 1, last).RangeAddress
        header = next(r for r in range(out.StartRow, last) if sh.getCellByPosition(1, r).Type.value == "VALUE")
        area.StartRow = header
        y = sh.getCellByPosition(0, out.EndRow + 2).Position.Y
        sh.Charts.addNewByName(name, Rectangle(0, y, 17000, 8500), (area,), False, True)
        c = sh.Charts.getByName(name).EmbeddedObject
        c.HasLegend, c.HasMainTitle, c.Title.String = False, True, title
        if chart == "bar":
            c.Diagram.Vertical = True
            c.Diagram.XAxis.ReverseDirection = True
        c.Diagram.DataCaption = 1  # show the numbers
        c.Diagram.Wall.FillStyle = NONE
        c.Diagram.YAxis.AutoMin, c.Diagram.YAxis.Min = False, 0  # bars must start at zero
    print(name, "rows", out.StartRow + 1, "to", out.EndRow + 1)
    return sh, out


def tidy(raw: Path, dst: Path) -> None:
    """Set what LibreOffice leaves out: plain labels, number formats and '% of row'."""
    labels = {"Count - prop_id": "Parcels", "Average - score": "Average score",
              "Average - share_of_max": "Average share of maximum", "Sum - remaining": "Parcels left",
              "Total Result": "Total", "- all -": "(All)"}
    builtin = {"#,##0": "3", "0%": "9", "0.0%": "10", "0.0": "2"}  # Excel's own format numbers
    by_name = {spec[0].split(" - ")[0].replace(" ", ""): spec[6][0] for spec in PIVOTS}
    with zipfile.ZipFile(raw) as zin, zipfile.ZipFile(dst, "w", zipfile.ZIP_DEFLATED) as zout:
        names = [n for n in zin.namelist() if n.startswith("xl/pivotTables/pivotTable")]
        sources = {}
        for n in names:  # each pivot points to its cache, which names its source sheet
            rels = zin.read(n.replace("pivotTables/", "pivotTables/_rels/") + ".rels").decode()
            sources[n] = zin.read("xl/pivotCache/" + re.search(r"pivotCacheDefinition\d+\.xml", rels)[0]).decode()
        for item in zin.infolist():
            data = zin.read(item)
            if item.filename == "xl/sharedStrings.xml" or item.filename.startswith("xl/pivotTables/pivotTable"):
                text = data.decode()
                for old, new in labels.items():
                    text = text.replace(f">{old}<", f">{new}<").replace(f'name="{old}"', f'name="{new}"')
                if "<dataField " in text:
                    # show 0, not a blank, for combinations with no parcels, also after a refresh
                    text = text.replace("<pivotTableDefinition ", '<pivotTableDefinition missingCaption="0" ', 1)
                    if 'sheet="Parcels"' not in sources[item.filename]:  # keep the bottom total off after a refresh
                        text = text.replace("<pivotTableDefinition ", '<pivotTableDefinition rowGrandTotals="0" ', 1)
                    _, _, _, code, pct = by_name[re.search(r'<pivotTableDefinition[^>]* name="(\w+)"', text)[1]]
                    text = re.sub(r'(<dataField [^>]*?)(?: showDataAs="\w+")?(?: numFmtId="\d+")?/>',
                                  lambda m: m[1] + (' showDataAs="percentOfRow"' if pct else "")
                                  + f' numFmtId="{builtin[code]}"/>', text)
                data = text.encode()
            zout.writestr(item, data)


def main(src: Path, dst: Path) -> None:
    ctx = uno.getComponentContext()
    resolver = ctx.ServiceManager.createInstanceWithContext("com.sun.star.bridge.UnoUrlResolver", ctx)
    remote = resolver.resolve("uno:socket,host=localhost,port=2002;urp;StarOffice.ComponentContext")
    desktop = remote.ServiceManager.createInstanceWithContext("com.sun.star.frame.Desktop", remote)
    doc = desktop.loadComponentFromURL(src.resolve().as_uri(), "_blank", 0, (prop("Hidden", True),))
    try:
        head = used_range(doc.Sheets.getByName("Parcels"))
        head = doc.Sheets.getByName("Parcels").getCellRangeByPosition(0, 0, head.EndColumn, 0).DataArray[0]
        pivots = [p for p in PIVOTS if p[1] != "Parcels" or p[4] in head]  # the checks are optional
        about = doc.Sheets.getByName("About")
        warning = about.getCellByPosition(0, 1).String  # build_workbook.py writes it on made-up data only
        for i, spec in enumerate(pivots):
            add_pivot(doc, 1 + i, spec, warning if warning.startswith("MADE-UP") else "")
        r = used_range(about).EndRow + 2
        for i, text in enumerate(["Pivot sheets"] + [f"{p[0]}: {p[2]}" for p in pivots]):
            cell = about.getCellByPosition(0, r + i)
            cell.String, cell.CharFontName, cell.CharHeight = text, "Arial", 10 if i else 11
            cell.CharWeight = 100 if i else 150
        raw = dst.with_suffix(".raw.xlsx")
        doc.storeToURL(raw.resolve().as_uri(), (prop("FilterName", "Calc MS Excel 2007 XML"),))
    finally:
        doc.close(True)
    tidy(raw, dst)
    raw.unlink()
    print(f"wrote {dst}")


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]))
