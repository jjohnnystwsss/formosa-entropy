"""真實快照的驗收（規格 6.3）。只在本機已有 build/tw01 時執行，CI 不跑。

``pilot_tw01.csv`` 抄自規格第 6 節，只用來比對，程式不讀它。
"""

import os
from pathlib import Path

import pandas as pd
import pytest

from formosa_entropy.manifest import read_json
from formosa_entropy.pipeline import read_table

RUN = Path(os.environ.get("FE_SNAPSHOT_RUN", "build/tw01"))
PILOT = Path(__file__).parents[1] / "fixtures" / "pilot_tw01.csv"
REFERENCE = {
    "osmium": "4.4.0",
    "osmnx": "2.2.0",
    "networkx": "3.7",
    "numpy": "2.5.5",
    "geopandas": "1.2.1",
    "shapely": "2.2.0",
    "pyproj": "3.8.0",
    "scipy": "1.17.0",
}

pytestmark = [
    pytest.mark.snapshot,
    pytest.mark.skipif(not (RUN / "summary.csv").exists(), reason=f"沒有 {RUN}"),
]


@pytest.fixture(scope="module")
def manifest():
    m = read_json(RUN / "manifest.json")
    same = all(m["versions"][k] == v for k, v in REFERENCE.items())
    if not (m["source"]["hash_matches_registry"] and same):
        pytest.skip("快照或套件版本和先導試算不同，先導數字不是驗收標準")
    return m


def test_pilot_numbers(manifest):
    s = read_table(RUN, "summary.csv")
    s = s[s["variant_id"].eq("primary")].set_index(["station_code", "side_m"])
    pilot = pd.read_csv(PILOT, dtype={"station_code": str})
    columns = {
        "h": "h_nats",
        "local_h": "local_h_nats",
        "mi": "mi_nats",
        "null_mean": "null_mean",
        "excess": "excess_nats",
    }
    for p in pilot.itertuples():
        row = s.loc[(p.station_code, 4000)]
        assert row["n_edges"] == p.n_edges
        assert row["length_km"] == pytest.approx(p.length_km, abs=1e-3)
        for mine, theirs in columns.items():
            assert row[theirs] == pytest.approx(getattr(p, mine), abs=2e-6), (p.station_code, mine)
        assert s.loc[(p.station_code, 2000), "h_nats"] == pytest.approx(p.h_2km, abs=2e-6)
        assert s.loc[(p.station_code, 6000), "h_nats"] == pytest.approx(p.h_6km, abs=2e-6)


def test_all_planned_outputs_exist(manifest):
    s, cells = read_table(RUN, "summary.csv"), read_table(RUN, "cells.csv")
    perms = read_table(RUN, "permutations.csv")
    assert len(s) == 72
    assert s["variant_id"].eq("primary").sum() == 18
    assert perms.groupby(["station_code", "variant_id"]).size().tolist() == [499] * 12
    main = cells[cells["variant_id"].eq("primary") & cells["side_m"].eq(4000)]
    assert main.groupby("station_code").size().tolist() == [16] * 6
