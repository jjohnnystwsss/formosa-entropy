"""F03、F04、F06：路段過濾、平行路與方格歸屬。"""

import math

import geopandas as gpd
import numpy as np
import osmnx as ox
import pytest
from shapely.geometry import LineString, Point

from formosa_entropy.config import Station, StudyConfig
from formosa_entropy.measures.sensitivity import Variant, evaluate
from formosa_entropy.network.assign import Grid, assign_cells, inside
from formosa_entropy.network.build import (
    curve_segments,
    edge_table,
    inclusion_state,
    load_network,
    osmnx_entropy,
    station_edges,
    station_xy,
)
from formosa_entropy.synthetic import OsmXmlBuilder

STATION = Station("9001", "測試", "Test", 23.7, 119.9)
STUDY = StudyConfig(stations=("9001",), permutations=5)
ORIGIN = (STATION.lat, STATION.lon)
MAIN = Variant("primary", 4000, "", 36, 10.0)
LINE = LineString([(0, 0), (1, 1)])


def edges_from(table, **changes):
    return station_edges(table.assign(**changes) if changes else table, STATION, STUDY)


# --- F03 ------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("u", "v", "geometry", "length", "bearing", "state"),
    [
        (1, 1, LINE, 50.0, math.nan, "self_loop"),
        (1, 2, LINE, 9.999, 10.0, "short"),
        (1, 2, LINE, 10.0, 10.0, "valid"),
        (1, 2, LINE, 50.0, math.nan, "invalid_bearing"),
        (1, 2, LINE, math.nan, 10.0, "invalid_length"),
        (1, 2, LINE, 0.0, 10.0, "invalid_length"),
        (1, 2, None, 50.0, 10.0, "invalid_geometry"),
        (1, 2, Point(0, 0), 50.0, 10.0, "invalid_geometry"),
    ],
)
def test_f03_inclusion_state(u, v, geometry, length, bearing, state):
    assert inclusion_state(u, v, geometry, length, bearing, 10.0) == state


def _hand_table(rows):
    """rows：(u, v, key, dx, dy, length, bearing, state)"""
    names = ["u", "v", "key", "dx_m", "dy_m", "length_m", "bearing_deg", "inclusion_state"]
    frame = gpd.GeoDataFrame([dict(zip(names, r, strict=True)) for r in rows], columns=names)
    frame["edge_order"] = np.arange(len(frame))
    return frame


def test_f03_only_valid_edges_are_counted():
    table = _hand_table(
        [
            (1, 1, 0, 0, 0, 80.0, math.nan, "self_loop"),
            (1, 2, 0, 0, 0, 9.999, 0.0, "short"),
            (2, 3, 0, 0, 0, 10.0, 0.0, "valid"),
            (3, 4, 0, 0, 0, 90.0, math.nan, "invalid_bearing"),
        ]
    )
    result = evaluate("9001", table, None, MAIN, STUDY)
    assert result.summary["n_edges"] == 1
    assert result.summary["length_km"] == pytest.approx(0.010)
    assert result.summary["h_nats"] == pytest.approx(math.log(2), abs=1e-9)
    assert result.summary["status"] == "low_support"
    # 門檻改為 0 時只放回短邊，自環與無效方位仍排除
    zero = evaluate("9001", table, None, Variant("z", 4000, "", 36, 0.0), STUDY)
    assert zero.summary["n_edges"] == 2


def test_f03_no_valid_edges_is_empty_not_zero():
    table = _hand_table([(1, 2, 0, 0, 0, 5.0, 0.0, "short")])
    v = Variant("primary", 4000, "", 36, 10.0, permute=True)
    result = evaluate("9001", table, None, v, STUDY)
    assert result.summary["status"] == "empty"
    for field in ("h_nats", "local_h_nats", "mi_nats", "null_mean", "excess_nats"):
        assert result.summary[field] is None
    assert result.permutations is None
    assert len(result.cells) == 16
    assert result.cells["h_cell"].isna().all()


# --- F04 ------------------------------------------------------------------------------


@pytest.fixture(scope="module")
def parallel_network(tmp_path_factory):
    """路口 A、B 之間有一條直路與一條向外彎的平行路，兩端各接兩條短支路。"""
    b = OsmXmlBuilder()
    a, z = b.node_m(ORIGIN, 0, -100), b.node_m(ORIGIN, 0, 100)
    bend = b.node_m(ORIGIN, 60, 0)
    stubs = [b.node_m(ORIGIN, x, y) for x, y in ((-40, -140), (40, -140), (-40, 140), (40, 140))]
    b.way([a, z], highway="residential")
    b.way([a, bend, z], highway="residential")
    for end, stub in zip((a, a, z, z), stubs, strict=True):
        b.way([end, stub], highway="residential")
    path = b.write(tmp_path_factory.mktemp("parallel") / "p.osm")
    return load_network(path, STUDY), (a, z)


def test_f04_reverse_copy_counts_once_parallel_road_stays(parallel_network):
    net, (a, z) = parallel_network
    assert net.stats["directed_edges_simplified"] == 2 * net.stats["undirected_edges"]
    between = net.edges[net.edges[["u", "v"]].apply(lambda r: set(r) == {a, z}, axis=1)]
    assert len(between) == 2
    assert between["key"].nunique() == 2
    straight, bent = 200.0, 2 * math.hypot(60, 100)
    assert between["length_m"].sum() == pytest.approx(straight + bent, rel=5e-3)
    # 兩條的端點相同，端點方位也相同；彎道變體才會分開
    edges = edges_from(between)
    h = evaluate("9001", edges, None, MAIN, STUDY).summary["h_nats"]
    assert h == pytest.approx(math.log(2), abs=1e-9)
    segments = curve_segments(edges)
    assert segments.groupby("edge_order")["share"].sum().to_numpy() == pytest.approx([1.0, 1.0])
    curved = evaluate("9001", edges, segments, Variant("c", 4000, "", 36, 10.0, curve=True), STUDY)
    assert curved.summary["h_nats"] > h + 0.1
    assert curved.bins.query("scope == 'global'")["weight"].sum() == pytest.approx(
        edges["length_m"].sum(), rel=1e-12
    )


def test_straight_edge_segment_bearing_equals_baseline(parallel_network):
    net, _ = parallel_network
    edges = edges_from(net.edges)
    segments = curve_segments(edges).set_index("edge_order")
    straight = edges[edges["lonlat"].map(lambda g: len(g.coords) == 2)]
    assert len(straight) >= 5
    for row in straight.itertuples():
        diff = abs(segments.loc[row.edge_order, "bearing_deg"] - row.bearing_deg) % 180.0
        assert min(diff, 180.0 - diff) < 1e-3


def test_length_is_osmnx_length_not_projected_length(parallel_network):
    net, _ = parallel_network
    table = edge_table(net.undirected, STUDY)
    lookup = {(u, v, k): d["length"] for u, v, k, d in net.undirected.edges(keys=True, data=True)}
    for row in table.itertuples():
        assert row.length_m == lookup[row.u, row.v, row.key]


# --- F06 ------------------------------------------------------------------------------


def test_f06_window_and_cell_boundaries():
    grid = Grid(4000, 1000)
    below = np.nextafter(2000.0, 0)
    dx = np.array([0.0, -2000.0, below, 2000.0, 0.0, -2000.0000001])
    dy = np.array([0.0, -2000.0, below, 0.0, 2000.0, 0.0])
    keep = inside(dx, dy, 4000)
    assert keep.tolist() == [True, True, True, False, False, False]
    cell, row, col = assign_cells(dx[keep], dy[keep], grid)
    assert list(zip(row.tolist(), col.tolist(), strict=True)) == [(2, 2), (0, 0), (3, 3)]
    assert cell.tolist() == [10, 0, 15]
    with pytest.raises(ValueError, match="視窗內"):
        assign_cells([2000.0], [0.0], grid)


def test_f06_half_shift_formula_matches_spec():
    rng = np.random.default_rng(2)
    dx, dy = rng.uniform(-2000, 2000, (2, 500))
    _, row, col = assign_cells(dx, dy, Grid(4000, 1000, shifted=True))
    np.testing.assert_array_equal(col, np.floor((dx + 2500) / 1000))
    np.testing.assert_array_equal(row, np.floor((dy + 2500) / 1000))
    assert {*row, *col} == {0, 1, 2, 3, 4}
    assert Grid(4000, 1000, shifted=True).bounds(0, 4) == (1500, -2000, 2000, -1500)


def test_f06_crossing_edges_count_once_at_full_length(tmp_path):
    b = OsmXmlBuilder()
    # 一條跨出東側視窗界、中點在界內；一條中點在界外；一條中點在站點旁
    ways = [((1500, 100), (2300, 100)), ((1900, 300), (2500, 300)), ((-290, 5), (310, 5))]
    for p, q in ways:
        b.way([b.node_m(ORIGIN, *p), b.node_m(ORIGIN, *q)], highway="residential")
    net = load_network(b.write(tmp_path / "w.osm"), STUDY)
    edges = edges_from(net.edges)
    result = evaluate("9001", edges, None, MAIN, STUDY)
    assert result.summary["n_edges"] == 2
    assert result.summary["length_km"] == pytest.approx(1.4, rel=5e-3)
    used = result.cells[result.cells["n_edges"] > 0]
    assert (used["row"].tolist(), used["col"].tolist()) == ([2, 2], [2, 3])
    assert result.cells["contribution"].sum() == pytest.approx(result.summary["mi_nats"], abs=1e-12)
    assert (result.cells["n_edges"] == 0).sum() == 14


def test_station_projection_round_trip():
    x, y = station_xy(Station("1210", "新竹", "Hsinchu", 24.80157, 120.97157), STUDY)
    # TM2 121 分帶：中央經線在 250 km，新竹在其西側不到 3 km
    assert 246_000 < x < 248_000
    assert 2_743_000 < y < 2_745_000


def test_osmnx_reference_uses_the_same_edges(parallel_network):
    net, _ = parallel_network
    edges = edges_from(net.edges)
    ours = evaluate("9001", edges, None, MAIN, STUDY).summary
    ref = osmnx_entropy(net.undirected, edges, STUDY, 4000)
    assert ref["n_edges"] == ours["n_edges"]
    assert ref["h_nats"] == pytest.approx(ours["h_nats"], abs=1e-9)
    assert ox.__version__ == "2.2.0"
