"""share: a ZIP of the map, top-50 table and one-page report without owner details (D59).

The everyday files in out/<fips>/ show owner names. This builds a second copy from parcels
whose owner columns are removed first, so a name can't reach the map, table or PDF.
Parcel IDs and locations stay in, and anyone can look those up on the county's website.
The normal outputs are not touched.
"""

from __future__ import annotations

import tempfile
import zipfile
from pathlib import Path

from . import export_csv, export_map, export_pdf, export_public, io, summary

README = """{county}: raw-land screening results

map.html        every scored parcel, by grade (open it in a browser, online)
top50.csv       the {n} best-ranked parcels
parcel_01.pdf   one page on the best parcel with a usable value

{provisional}{limits}

offer_low and offer_high in the table are 30% and 40% of the tax appraisal. They are arithmetic,
not a suggested price.

Owner names, mailing addresses and site addresses were left out of this copy. Parcel IDs and
locations are still in it, and the county's public website may show who owns each parcel.
"""


def run_share(cfg: dict, root: Path) -> Path:
    """Write out/<fips>/share_<fips>.zip and return its path."""
    scored = io.read_geoparquet(io.resolve_path(root, cfg["interim"]["scored"]))
    table = export_csv.build_top50(scored, cfg)[export_public.PUBLIC_COLUMNS]
    out = io.resolve_path(root, cfg["output"]["dir"])
    out.mkdir(parents=True, exist_ok=True)
    path = out / f"share_{cfg['project']['county_fips']}.zip"
    provisional = summary.provisional_note(cfg, summary.read_enrich_meta(cfg, root))
    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp)
        text = README.format(county=cfg["project"]["county_name"], n=len(table), limits=summary.LIMITS,
                             provisional=f"{provisional}\n\n" if provisional else "")
        (d / "READ ME FIRST.txt").write_text(text, encoding="utf-8")
        table.to_csv(d / "top50.csv", index=False, lineterminator="\n")
        export_map.run_export_map(cfg, root, shared_to=d / "map.html")
        export_pdf.run_export_pdf(cfg, root, shared_to=d / "parcel_01.pdf")
        with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
            for f in sorted(d.iterdir(), key=lambda f: f.name):  # Windows paths sort without case
                z.write(f, f.name)
    return path
