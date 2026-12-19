"""真實快照的回歸測試。只在本機已有 build/tw01 時執行，平常的 CI 不跑。

``reference_tw01.csv`` 是寫這個套件之前，用同一份快照、站表與套件版本另外算出的參考值。
它只用來比對，分析程式不讀它。
"""

import os
from pathlib import Path

import geopandas as gpd
import networkx as nx
import osmnx as ox
import pandas as pd
import pytest

from formosa_entropy.manifest import read_json
from formosa_entropy.pipeline import read_table

RUN = Path(os.environ.get("FE_SNAPSHOT_RUN", "build/tw01"))
REFERENCE_VALUES = Path(__file__).parents[1] / "fixtures" / "reference_tw01.csv"
REFERENCE_VERSIONS = {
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
    same = all(m["versions"][k] == v for k, v in REFERENCE_VERSIONS.items())
    if not (m["source"]["hash_matches_registry"] and same):
        pytest.skip("快照或套件版本和參考值不同，數字本來就可能不一樣")
    return m


def test_reference_numbers(manifest):
    s = read_table(RUN, "summary.csv")
    s = s[s["variant_id"].eq("primary")].set_index(["station_code", "side_m"])
    reference = pd.read_csv(REFERENCE_VALUES, dtype={"station_code": str})
    columns = {
        "h": "h_nats",
        "local_h": "local_h_nats",
        "mi": "mi_nats",
        "null_mean": "null_mean",
        "excess": "excess_nats",
    }
    for p in reference.itertuples():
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


def test_local_entropy_against_osmnx(manifest):
    """真實主窗的 H_local 用 OSMnx 逐格重算，不經過本專案的分解程式。"""
    edges = gpd.read_parquet(RUN / "edges.parquet")
    s = read_table(RUN, "summary.csv").set_index(["station_code", "side_m", "variant_id"])
    for code, mine in edges[edges["inclusion_state"].eq("valid")].groupby("station_code"):
        here = mine[
            mine["dx_m"].between(-2000, 2000, inclusive="left")
            & mine["dy_m"].between(-2000, 2000, inclusive="left")
        ]
        cells = [(here["dx_m"] // 1000).rename("c"), (here["dy_m"] // 1000).rename("r")]
        local = 0.0
        for _, part in here.groupby(cells):
            g = nx.MultiGraph(crs="EPSG:4326")
            for e in part.itertuples():
                g.add_edge(e.u, e.v, bearing=e.bearing_deg, length=e.length_m)
            h = ox.bearing.orientation_entropy(g, num_bins=36, min_length=10, weight="length")
            local += part["length_m"].sum() / here["length_m"].sum() * h
        assert local == pytest.approx(s.loc[(code, 4000, "primary"), "local_h_nats"], abs=1e-9)
