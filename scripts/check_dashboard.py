"""Use the dashboard the way a person would, and check what comes out.

    uv run parcels ui --headless          # in one window
    uv run --no-project --with playwright==1.66.1 python scripts/check_dashboard.py --browser msedge

Opens the running dashboard in a real browser, clicks "Run screener", waits for the results,
checks the map, the files and the copy to share, and prints counts. It never prints parcels,
owners or addresses, because the log of an automated run on GitHub is public.
Used by .github/workflows/windows-full-run.yml.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import time
import zipfile
from pathlib import Path

from playwright.sync_api import Page, sync_playwright

PRIVATE = {"owner_name", "mail_city", "mail_state", "mail_addr", "mail_line1", "mail_line2", "mail_zip", "situs"}


def wait_for_results(page: Page, minutes: float) -> float:
    """Wait for the run to finish; stop with the dashboard's own message if it fails."""
    start = time.monotonic()
    done = page.get_by_text("Done — results for")
    failed = page.get_by_test_id("stAlertContentError")
    shown: set[str] = set()
    while not done.or_(failed).count():
        # the stages and sources as the dashboard names them, so a stuck run says where it stopped
        for line in "\n".join(page.get_by_test_id("stExpander").all_inner_texts()).splitlines():
            if line.endswith(("…", " ready")) and line not in shown:
                shown.add(line)
                print(f"  {(time.monotonic() - start) / 60:4.1f} min  {line}", flush=True)
        if time.monotonic() - start > minutes * 60:
            raise SystemExit(f"Not finished after {minutes:g} minutes. The last line above is where it was.")
        page.wait_for_timeout(5_000)
    if failed.count():
        raise SystemExit(f"The dashboard reported a failure: {failed.first.inner_text()[:400]}")
    return time.monotonic() - start


def check_files(out: Path, fips: str) -> dict:
    summary = json.loads((out / "run_summary.json").read_text(encoding="utf-8"))
    with open(out / "top50.csv", encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    assert rows and len(rows) == min(50, summary["scored"]), "top50.csv has the wrong number of rows"
    assert sum(summary["grades"].values()) == summary["scored"], "grades don't add up"
    for r in rows:
        parts = sum(float(v) for k, v in r.items() if k.startswith("s_"))
        assert abs(parts - float(r["score"])) <= 0.1, f"rank {r['rank']}: points don't add up to the score"
    assert (out / "map.html").stat().st_size > 100_000, "the map is empty"
    assert (out / "parcel_01.pdf").read_bytes().startswith(b"%PDF"), "the report is not a PDF"
    return {"county": summary["county"], "parcels in": summary["funnel"][0]["remaining"],
            "scored": summary["scored"], **{f"grade {k}": v for k, v in summary["grades"].items()},
            "top50.csv sha256": hashlib.sha256((out / "top50.csv").read_bytes()).hexdigest()}


def failed_downloads(raw: Path) -> list[str]:
    """Sources that were down. The dashboard still scores without them, at half points."""
    sources = json.loads((raw / "manifest.json").read_text(encoding="utf-8"))["sources"]
    return sorted(s["name"] for s in sources if s["status"] == "FAILED")


def check_shared_copy(data: bytes) -> None:
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        assert {"map.html", "top50.csv", "parcel_01.pdf"} <= set(z.namelist()), "the shared copy is incomplete"
        header = set(z.read("top50.csv").decode("utf-8").splitlines()[0].split(","))
        assert not header & PRIVATE, "the shared table has owner columns"
        assert b"owner_name" not in z.read("map.html"), "the shared map has owner names"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://localhost:8501")
    ap.add_argument("--workspace", type=Path, default=Path.cwd(), help="folder that holds out/")
    ap.add_argument("--fips", default="48257", help="county code to pick")
    ap.add_argument("--browser", help="installed browser to use, such as msedge or chrome")
    ap.add_argument("--browser-path", help="or the path of a Chromium program")
    ap.add_argument("--minutes", type=float, default=60, help="how long to wait for the run")
    ap.add_argument("--report", type=Path, help="also append the result to this file, as Markdown")
    a = ap.parse_args()

    with sync_playwright() as p:
        browser = p.chromium.launch(channel=a.browser, executable_path=a.browser_path)
        page = browser.new_page(viewport={"width": 1400, "height": 1000})
        page.goto(a.url)
        run = page.get_by_role("button", name="Run screener")
        run.wait_for(timeout=120_000)
        county = page.get_by_role("combobox").first
        county.click()
        county.fill(a.fips)
        page.get_by_role("option").filter(has_text=a.fips).click()
        page.get_by_text(f"County code {a.fips}").wait_for(timeout=60_000)
        print(f"Picked county {a.fips} and clicked Run screener", flush=True)
        run.click()
        seconds = wait_for_results(page, a.minutes)
        print(f"Finished in {seconds / 60:.1f} minutes", flush=True)

        view = page.frame_locator("iframe")
        view.locator("#list .row").first.wait_for(timeout=120_000)
        ranked = int(view.locator("#count").inner_text().split()[0].replace(",", ""))

        page.get_by_role("tab", name="Downloads").click()
        page.get_by_role("button", name="Make a copy to share").click()
        link = page.get_by_role("button", name="Download the copy without owner names")
        link.wait_for(timeout=300_000)
        with page.expect_download() as d:
            link.click()
        check_shared_copy(Path(d.value.path()).read_bytes())
        browser.close()

    result = check_files(a.workspace / "out" / a.fips, a.fips)
    result |= {"minutes": round(seconds / 60, 1), "parcels ranked on the map page": ranked,
               "copy to share": "no owner names or addresses"}
    assert ranked == result["scored"], "the map page ranks a different number of parcels"
    missing = failed_downloads(a.workspace / "data" / "raw" / a.fips)
    result["downloads that failed"] = ", ".join(missing) or "none"
    for k, v in result.items():
        print(f"  {k}: {v}")
    if a.report:
        with open(a.report, "a", encoding="utf-8") as f:
            f.write("| Check | Result |\n|---|---|\n" + "".join(f"| {k} | {v} |\n" for k, v in result.items()))
    if missing:
        raise SystemExit("The run finished, but without every source. Run it again later for full results.")
    print("Everything checked out.")


if __name__ == "__main__":
    main()
