"""合成資料走完整條管線：資料契約、原子替換、partial 與 F09 截斷。"""

import math
import shutil

import geopandas as gpd
import numpy as np
import osmium
import pandas as pd
import pytest

from conftest import demo_inputs
from formosa_entropy.errors import ConfigError, NumericCheckError, SourceError
from formosa_entropy.manifest import read_json, write_json
from formosa_entropy.pipeline import TABLES, analyze, build, read_table

KEY = ["station_code", "side_m", "variant_id"]


def snapshot_of(folder):
    return {p.name: p.read_bytes() for p in sorted(folder.iterdir()) if p.is_file()}


def test_summary_contract(demo_run_master):
    s = read_table(demo_run_master, "summary.csv")
    assert not s.duplicated(KEY).any()
    assert len(s) == 2 * 12
    assert s["station_code"].tolist() == sorted(s["station_code"])
    expected = [
        *KEY,
        "n_edges",
        "length_km",
        "nonempty_cells",
        "sparse_cells",
        "h_nats",
        "local_h_nats",
        "mi_nats",
        "null_mean",
        "null_q025",
        "null_q975",
        "excess_nats",
        "status",
    ]
    assert [c for c in s.columns if c in expected] == sorted(expected, key=list(s.columns).index)
    assert set(expected) <= set(s.columns)
    main = s[s["side_m"].eq(4000)].set_index(["station_code", "variant_id"])
    for code in ("9001", "9002"):
        primary, shifted = main.loc[(code, "primary")], main.loc[(code, "grid_half_shift")]
        assert primary["h_nats"] == pytest.approx(shifted["h_nats"], abs=1e-9)
        assert primary["mi_nats"] != pytest.approx(shifted["mi_nats"], abs=1e-6)
        curve = main.loc[(code, "curve_segments")]
        assert curve["length_km"] == pytest.approx(primary["length_km"], rel=1e-12)
    # 沒有重排的設定不可帶著重排欄位
    no_null = s[~s["variant_id"].isin(["primary", "grid_half_shift"])]
    assert no_null[["null_mean", "excess_nats"]].isna().all().all()


def test_cells_bins_permutations_contract(demo_run_master):
    s = read_table(demo_run_master, "summary.csv").set_index(KEY)
    cells = read_table(demo_run_master, "cells.csv")
    bins = read_table(demo_run_master, "bins.csv")
    perms = read_table(demo_run_master, "permutations.csv")
    n = cells.groupby(KEY).size()
    assert n.xs(4000, level="side_m").xs("primary", level="variant_id").tolist() == [16, 16]
    assert n.xs("grid_half_shift", level="variant_id").tolist() == [25, 25]
    total = cells.groupby(KEY)["contribution"].sum()
    np.testing.assert_allclose(total, s.loc[total.index, "mi_nats"], atol=1e-9)
    glob = bins[bins["scope"].eq("global")].groupby(KEY)
    np.testing.assert_allclose(glob["share"].sum(), 1.0, atol=1e-12)
    h = glob["share"].apply(lambda p: -(p[p > 0] * np.log(p[p > 0])).sum())
    np.testing.assert_allclose(h, s.loc[h.index, "h_nats"], atol=1e-9)
    local = bins[bins["scope"].eq("cell") & bins["share"].notna()]
    np.testing.assert_allclose(local.groupby([*KEY, "cell_id"])["share"].sum(), 1.0, atol=1e-12)
    assert perms.groupby(["station_code", "variant_id"]).size().tolist() == [25] * 4


def test_demo_towns_behave_as_designed(demo_run_master):
    """甲城四區各轉不同角度，I 應明顯高於重排；乙城只有一個主方向。"""
    s = read_table(demo_run_master, "summary.csv")
    main = s[s["side_m"].eq(4000) & s["variant_id"].eq("primary")].set_index("station_code")
    assert main.loc["9001", "mi_nats"] > main.loc["9001", "null_q975"]
    assert main.loc["9001", "mi_nats"] > main.loc["9002", "mi_nats"] + 0.5
    assert main.loc["9002", "h_nats"] == pytest.approx(math.log(4), abs=0.4)


def test_quality_and_manifest(demo_run_master):
    q, m = read_json(demo_run_master / "quality.json"), read_json(demo_run_master / "manifest.json")
    assert q["run_id"] == m["run_id"]
    assert m["analysis"]["sensitivity_complete"] is True
    assert q["analysis"]["osmnx_max_abs_error_nats"] < 1e-9
    town = q["extract"]["0.05"]["stations"]["9002"]
    assert town["ways_not_included_by_highway"] == {"footway": 1}
    assert town["ways_excluded_by_reason"] == {"access=private": 1}
    assert set(q["analysis"]["margin_check"]) == {"9001", "9002"}
    edges = gpd.read_parquet(demo_run_master / "edges.parquet")
    assert edges.crs.to_epsg() == 3826
    assert pd.api.types.is_string_dtype(edges["station_code"])


def test_rerun_is_byte_identical(demo_run):
    before = {n: (demo_run / n).read_bytes() for n in TABLES}
    analyze(demo_run, sensitivity=True)
    assert before == {n: (demo_run / n).read_bytes() for n in TABLES}


def test_partial_run_is_labelled(demo_run):
    info = analyze(demo_run, sensitivity=True, only=["9001"])
    manifest = read_json(demo_run / "manifest.json")
    assert info["partial"] is True
    assert manifest["analysis"]["partial"] is True
    assert manifest["analysis"]["sensitivity_complete"] is False
    assert set(read_table(demo_run, "summary.csv")["station_code"]) == {"9001"}
    with pytest.raises(ConfigError, match="不含站碼"):
        analyze(demo_run, sensitivity=False, only=["1000"])


def test_osmnx_mismatch_stops_and_keeps_tables(demo_run):
    before = {n: (demo_run / n).read_bytes() for n in TABLES}
    quality = read_json(demo_run / "quality.json")
    quality["osmnx_reference"]["9001"]["4000"]["h_nats"] += 1e-6
    write_json(demo_run / "quality.json", quality)
    with pytest.raises(NumericCheckError, match="OSMnx 不符"):
        analyze(demo_run, sensitivity=False)
    assert before == {n: (demo_run / n).read_bytes() for n in TABLES}


@pytest.fixture(scope="module")
def demo_pbf(demo_xml, tmp_path_factory):
    path = tmp_path_factory.mktemp("pbf") / "demo.osm.pbf"
    with osmium.SimpleWriter(str(path)) as writer:
        for obj in osmium.FileProcessor(str(demo_xml)):
            writer.add(obj)
    return path


def test_pbf_and_xml_sources_agree(demo_pbf, demo_run_master, tmp_path):
    build(demo_inputs(demo_pbf, tmp_path / "cache"), tmp_path / "run")
    analyze(tmp_path / "run", sensitivity=False)
    a = read_table(tmp_path / "run", "summary.csv").set_index(KEY)
    b = read_table(demo_run_master, "summary.csv").set_index(KEY).loc[a.index]
    np.testing.assert_allclose(a["h_nats"], b["h_nats"], atol=1e-12)
    ids = [read_json(r / "manifest.json")["run_id"] for r in (tmp_path / "run", demo_run_master)]
    assert ids[0] != ids[1]  # 來源位元組不同就是不同的 run


def test_f09_truncated_pbf_keeps_last_valid_run(demo_pbf, demo_run, tmp_path):
    broken = tmp_path / "broken.osm.pbf"
    broken.write_bytes(demo_pbf.read_bytes()[:-200])
    before = snapshot_of(demo_run)
    with pytest.raises(SourceError, match=r"截斷|損毀"):
        build(demo_inputs(broken, tmp_path / "cache"), demo_run)
    assert snapshot_of(demo_run) == before
    assert [p.name for p in demo_run.parent.iterdir() if p.name.startswith(".")] == []
    assert not any((tmp_path / "cache").glob("extract-*"))


def test_unresolved_nodes_stop_the_build(demo_xml, demo_run, tmp_path):
    text = demo_xml.read_text(encoding="utf-8").splitlines()
    dropped = next(i for i, line in enumerate(text) if '<node id="5"' in line)
    broken = tmp_path / "missing.osm"
    broken.write_text("\n".join(text[:dropped] + text[dropped + 1 :]), encoding="utf-8")
    before = snapshot_of(demo_run)
    with pytest.raises(SourceError, match="缺漏節點"):
        build(demo_inputs(broken, tmp_path / "cache"), demo_run)
    assert snapshot_of(demo_run) == before


def test_source_without_roads_near_stations_is_an_error(tmp_path):
    path = tmp_path / "empty.osm"
    path.write_text('<osm version="0.6"><node id="1" version="1" lat="1" lon="1"/></osm>')
    with pytest.raises(SourceError, match="沒有任何候選道路"):
        build(demo_inputs(path, tmp_path / "cache"), tmp_path / "run")
    assert not (tmp_path / "run").exists()


def test_tampered_cache_is_rebuilt(demo_xml, tmp_path):
    first = build(demo_inputs(demo_xml, tmp_path / "cache"), tmp_path / "run")
    again = build(demo_inputs(demo_xml, tmp_path / "cache"), tmp_path / "run")
    assert (first["cache_reused"], again["cache_reused"]) == (False, True)
    xml = next((tmp_path / "cache").glob("extract-*/roads-050.osm"))
    xml.write_text(xml.read_text(encoding="utf-8")[:500], encoding="utf-8")
    third = build(demo_inputs(demo_xml, tmp_path / "cache"), tmp_path / "run")
    assert third["cache_reused"] is False
    shutil.rmtree(tmp_path / "cache")
