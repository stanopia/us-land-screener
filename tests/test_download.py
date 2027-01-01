"""Downloads that go wrong, and the Texas parcel, elevation and county-name steps."""

from __future__ import annotations

import io as stdio
import zipfile

import pytest
import requests

from parcels import fetch
from parcels.config import resolve_county


class _File:
    """A streamed response. `breaks` drops the connection after the first chunk."""

    def __init__(self, body: bytes, status: int = 200, breaks: bool = False):
        self.body, self.status, self.breaks, self.text, self.encoding = body, status, breaks, "", None

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def raise_for_status(self):
        if self.status >= 400:
            raise requests.HTTPError(f"{self.status} error", response=None)

    def iter_content(self, chunk_size):
        yield self.body[:4]
        if self.breaks:
            raise requests.ConnectionError("dropped")
        yield self.body[4:]


class _Session:
    def __init__(self, response):
        self.response, self.urls = response, []

    def get(self, url, **kwargs):
        self.urls.append(url)
        return self.response


def _zip(*names: str) -> bytes:
    buf = stdio.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for n in names:
            z.writestr(n, "x")
    return buf.getvalue()


@pytest.fixture
def texas(scoring_cfg, tmp_path):
    return resolve_county(scoring_cfg, "48257", root=tmp_path)[0], tmp_path


def test_an_interrupted_download_never_looks_finished(tmp_path):
    dest = tmp_path / "file.zip"
    with pytest.raises(requests.ConnectionError):
        fetch._download(_Session(_File(b"12345678", breaks=True)), "u", dest, 5, False)
    assert not dest.exists()


def test_a_failed_refresh_keeps_the_copy_on_disk(tmp_path):
    dest = tmp_path / "file.zip"
    dest.write_bytes(b"last month")
    with pytest.raises(requests.ConnectionError):
        fetch._download(_Session(_File(b"12345678", breaks=True)), "u", dest, 5, True)
    assert dest.read_bytes() == b"last month"


def test_a_file_on_disk_is_reused_unless_forced(tmp_path):
    dest, sess = tmp_path / "file.zip", _Session(_File(b"12345678"))
    assert fetch._download(sess, "u", dest, 5, False) == 8
    fetch._download(sess, "u", dest, 5, False)
    assert len(sess.urls) == 1
    fetch._download(sess, "u", dest, 5, True)
    assert len(sess.urls) == 2


def test_texas_parcels_are_unpacked_and_the_zip_removed(texas):
    cfg, root = texas
    sess = _Session(_File(_zip("deep/p.shp", "deep/p.dbf", "deep/p.prj", "readme.txt")))
    count, _ = fetch._fetch_parcels(sess, cfg, root, "48257", 5, False)
    assert count == 1 and "_48257_lp.zip" in sess.urls[0]
    got = {p.name for p in (root / "data/raw/48257/parcels").iterdir()}
    assert got == {"p.shp", "p.dbf", "p.prj"}
    assert not list(root.rglob("*.zip"))


def test_texas_parcels_say_what_to_do_when_the_file_is_missing_or_empty(texas):
    cfg, root = texas
    with pytest.raises(RuntimeError, match="get a parcel file from the county appraisal district"):
        fetch._fetch_parcels(_Session(_File(b"", status=404)), cfg, root, "48257", 5, False)
    with pytest.raises(RuntimeError, match=r"contained no \.shp or \.gdb"):
        fetch._fetch_parcels(_Session(_File(_zip("readme.txt"))), cfg, root, "48257", 5, False)


def test_elevation_tiles_are_shared_between_counties(texas, scoring_cfg, monkeypatch):
    monkeypatch.setattr(fetch, "_clip_dem_tile", lambda *a: False)  # the fallback to whole tiles
    cfg, root = texas
    sess = _Session(_File(b"elevation"))
    bbox = (-96.5, 32.4, -96.1, 32.8)
    assert fetch._fetch_dem(sess, cfg, root, "48257", bbox, 5, False)[0] == 1
    other = resolve_county(scoring_cfg, "48113", root=root)[0]
    fetch._fetch_dem(sess, other, root, "48113", bbox, 5, False)
    assert len(sess.urls) == 1
    assert (root / "data/raw/48113/dem/USGS_13_n33w097.tif").read_bytes() == b"elevation"


def test_county_name_lookup(texas):
    page = _File(b"")
    page.text = "STATE|STATEFP|COUNTYFP|COUNTYNS|COUNTYNAME\nTX|48|257|01383914|Kaufman County"
    assert fetch._county_name(_Session(page), texas[0], "48257", 5) == "Kaufman County, TX"
    assert fetch._county_name(_Session(page), texas[0], "48999", 5) == "County 48999"


def test_remote_image_reads_use_threads_that_never_end():
    """On Windows the program can freeze when a thread that read a remote image ends (D58)."""
    import threading

    def read(i):
        if i == 9:
            raise OSError("dropped")
        return i, threading.current_thread()

    got = list(fetch._map_web_reads(read, range(8), 3))
    again = list(fetch._map_web_reads(read, range(8), 3))
    assert [i for i, _ in got] == list(range(8))
    threads = {t for _, t in got + again}
    assert all(t.is_alive() and t.daemon for t in threads)
    assert len(fetch._web_threads) < 8  # kept and reused, not started again for each call
    with pytest.raises(OSError, match="dropped"):
        list(fetch._map_web_reads(read, [1, 9, 2], 3))
