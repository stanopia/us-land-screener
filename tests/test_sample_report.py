"""The published sample must hold only invented parcels and match the current CSV layout."""

from pathlib import Path

import pandas as pd

from parcels.export_csv import CSV_COLUMNS

SAMPLE = Path(__file__).parents[1] / "docs" / "sample"


def test_sample_csv_is_made_up_and_current():
    t = pd.read_csv(SAMPLE / "sample-top50.csv")
    assert t["prop_id"].str.startswith("SAMPLE-").all()
    assert t["owner_name"].str.startswith("MADE-UP OWNER").all()
    assert set(t["mail_state"]) <= {"XX", "ZZ"} and set(t["mail_city"]) == {"Sampleville"}
    assert t["situs"].isna().all()
    # a new top-50 column means the sample needs rebuilding
    assert list(t.columns) == [c for c in CSV_COLUMNS if c not in ("lat", "lon", "maps_url")]
