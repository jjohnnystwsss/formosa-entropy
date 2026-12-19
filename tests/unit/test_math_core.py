"""F01、F02、F05、F07、F08：數學核心與 OSMnx 公開函式交叉核對。"""

import math

import networkx as nx
import numpy as np
import osmnx as ox
import pytest

from formosa_entropy.errors import NumericCheckError
from formosa_entropy.measures.decompose import decompose, effective_n, verify
from formosa_entropy.measures.orientation import (
    bin_centers,
    bin_edges,
    direction_matrix,
    opposite_bin,
    opposite_bin_disputes,
)
from formosa_entropy.measures.permutation import (
    null_mutual_information,
    permute_cells,
    stable_order,
    station_seed,
)
from formosa_entropy.network.assign import Grid, assign_cells
from formosa_entropy.synthetic import opening_scenarios

TOL = 1e-9
LN = math.log


def osmnx_entropy(bearings, lengths, n_bins=36, min_length=0.0):
    """用 MultiGraph 呼叫 OSMnx。無向圖由 OSMnx 自行補反向，這裡不可手動複製。"""
    g = nx.MultiGraph(crs="EPSG:4326")
    for i, (b, w) in enumerate(zip(bearings, lengths, strict=True)):
        g.add_edge(2 * i, 2 * i + 1, bearing=float(b), length=float(w))
    return ox.bearing.orientation_entropy(
        g, num_bins=n_bins, min_length=min_length, weight="length"
    )


def solve(bearings, weights, cells=None, n_cells=1, n_bins=36):
    cells = np.zeros(len(bearings), dtype=int) if cells is None else np.asarray(cells)
    m = direction_matrix(cells, bin_edges(bearings, n_bins), weights, n_cells, n_bins)
    d = decompose(m)
    verify(d, m, float(np.sum(weights)))
    return d


# --- F01 ------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("bearings", "expected"),
    [([0.0], LN(2)), ([0.0, 90.0], LN(4)), ([0.0, 90.0, 30.0, 120.0], LN(8))],
)
def test_f01_axes(bearings, expected):
    w = [100.0] * len(bearings)
    d = solve(bearings, w)
    assert d.h == pytest.approx(expected, abs=TOL)
    assert osmnx_entropy(bearings, w) == pytest.approx(d.h, abs=TOL)


@pytest.mark.parametrize(
    ("index", "h", "h_local", "mi"),
    [(0, LN(4), LN(4), 0.0), (1, LN(8), LN(4), LN(2)), (2, LN(8), LN(8), 0.0)],
)
def test_f01_opening_scenarios(index, h, h_local, mi):
    scenario = opening_scenarios()[index]
    d, _ = scenario.decomposition()
    assert (d.h, d.h_local, d.mi) == pytest.approx((h, h_local, mi), abs=TOL)
    assert d.contribution.sum() == pytest.approx(d.mi, abs=TOL)
    # 四格路段數相同，線段幾何與宣告的方位一致，且等長
    assert np.bincount([s.cell for s in scenario.segments]).tolist() == [24] * 4
    for s in scenario.segments:
        dx, dy = s.x2 - s.x1, s.y2 - s.y1
        assert math.hypot(dx, dy) == pytest.approx(0.7 / 3, abs=1e-12)
        drawn = math.degrees(math.atan2(dx, dy)) % 180.0
        assert min(abs(drawn - s.bearing), 180 - abs(drawn - s.bearing)) < 1e-9
        ox_, oy_ = s.cell % 2, s.cell // 2
        for x, y in ((s.x1, s.y1), (s.x2, s.y2)):
            assert ox_ < x < ox_ + 1 and oy_ < y < oy_ + 1


def test_f01_second_and_third_share_one_global_distribution():
    _, split, mixed = opening_scenarios()
    a, _ = split.decomposition()
    b, _ = mixed.decomposition()
    np.testing.assert_allclose(a.p_bin, b.p_bin, atol=1e-15)
    assert a.mi - b.mi == pytest.approx(LN(2), abs=TOL)


# --- F02 ------------------------------------------------------------------------------


def test_f02_bin_boundaries():
    assert bin_edges([359.9, 0.1, 355.0, 5.0, 185.0]).tolist() == [0, 0, 0, 1, 19]
    assert opposite_bin(bin_edges([5.0])).tolist() == bin_edges([185.0]).tolist()
    assert bin_centers()[1] == 10.0
    # 取模的浮點陷阱：極小負角仍在第 0 箱
    assert bin_edges([-1e-20, 360.0, np.nextafter(355.0, 0)]).tolist() == [0, 0, 35]


def test_f02_half_turn_leaves_distribution_unchanged():
    rng = np.random.default_rng(1)
    theta = rng.uniform(0, 360, 400)
    w = rng.uniform(10, 300, 400)
    cell = rng.integers(0, 16, 400)
    a = direction_matrix(cell, bin_edges(theta), w, 16)
    b = direction_matrix(cell, bin_edges((theta + 180.0) % 360.0), w, 16)
    np.testing.assert_allclose(a, b, rtol=0, atol=1e-9)
    assert opposite_bin_disputes(theta).size == 0


def test_opposite_disputes_are_reported_at_float_edges():
    # 加減 180 度時的捨入，會讓緊貼箱界下方的角度翻到另一側
    theta = np.array([5.0 - 3e-15, 42.0])
    assert opposite_bin_disputes(theta).tolist() == [0]


@pytest.mark.parametrize("bad", [0, 10, 34, -4])
def test_bins_must_be_multiple_of_four(bad):
    with pytest.raises(ValueError, match="4 的正倍數"):
        bin_edges([0.0], bad)


def test_nan_bearing_is_rejected_by_core():
    with pytest.raises(ValueError, match="NaN"):
        bin_edges([np.nan])


# --- F05 ------------------------------------------------------------------------------


@pytest.mark.parametrize("scale", [1.0, 1000.0])
def test_f05_unequal_lengths(scale):
    d = solve([0.0, 90.0], [1.0 * scale, 3.0 * scale])
    assert d.p_bin[[0, 9, 18, 27]] == pytest.approx([0.125, 0.375, 0.125, 0.375], abs=TOL)
    expected = -2 * (0.125 * LN(0.125) + 0.375 * LN(0.375))
    assert d.h == pytest.approx(expected, abs=TOL)


# --- 與 OSMnx 在隨機資料上對照 ----------------------------------------------------------


@pytest.mark.parametrize("n_bins", [24, 36, 72])
def test_matches_osmnx_on_random_edges(n_bins):
    rng = np.random.default_rng(7)
    theta = rng.uniform(0, 360, 1500)
    w = rng.lognormal(4, 1, 1500)
    d = solve(theta, w, rng.integers(0, 16, 1500), 16, n_bins)
    assert osmnx_entropy(theta, w, n_bins) == pytest.approx(d.h, abs=TOL)


def test_local_entropy_matches_osmnx_cell_by_cell():
    """H_local 與 I 的獨立核對：逐格呼叫 OSMnx，再依路長加權。"""
    rng = np.random.default_rng(11)
    theta, w = rng.uniform(0, 360, 800), rng.lognormal(4, 1, 800)
    cell = rng.integers(0, 16, 800)
    d = solve(theta, w, cell, 16)
    local = sum(
        w[cell == c].sum() / w.sum() * osmnx_entropy(theta[cell == c], w[cell == c])
        for c in range(16)
    )
    assert local == pytest.approx(d.h_local, abs=TOL)
    assert osmnx_entropy(theta, w) - local == pytest.approx(d.mi, abs=TOL)


# --- F07 ------------------------------------------------------------------------------


def _random_window(n=600, seed=3):
    rng = np.random.default_rng(seed)
    return (
        rng.uniform(-2000, 2000, n),
        rng.uniform(-2000, 2000, n),
        rng.uniform(0, 360, n),
        rng.lognormal(4, 1, n),
    )


def test_f07_moving_grid_keeps_h_and_changes_local():
    dx, dy, theta, w = _random_window()
    base, shifted = Grid(4000, 1000), Grid(4000, 1000, shifted=True)
    assert (base.n_cells, shifted.n_cells) == (16, 25)
    a = solve(theta, w, assign_cells(dx, dy, base)[0], 16)
    b = solve(theta, w, assign_cells(dx, dy, shifted)[0], 25)
    assert a.h == pytest.approx(b.h, abs=TOL)
    assert abs(a.h_local - b.h_local) > 1e-6


def test_f07_relabelling_cells_keeps_mi():
    dx, dy, theta, w = _random_window()
    cell = assign_cells(dx, dy, Grid(4000, 1000))[0]
    relabel = np.random.default_rng(9).permutation(16)
    a = solve(theta, w, cell, 16)
    b = solve(theta, w, relabel[cell], 16)
    assert a.mi == pytest.approx(b.mi, abs=TOL)
    np.testing.assert_allclose(a.contribution, b.contribution[relabel], atol=1e-12)


# --- F08 ------------------------------------------------------------------------------


def test_f08_permutation_is_reproducible_and_conserves():
    dx, dy, theta, w = _random_window()
    n = len(w)
    rng = np.random.default_rng(5)
    u, v, key = rng.integers(1, 200, n), rng.integers(200, 400, n), np.arange(n)
    cell = assign_cells(dx, dy, Grid(4000, 1000))[0]
    k = bin_edges(theta)
    seed = station_seed(20261219, "1210")
    assert seed == 20262429

    def run(order):
        o = order[stable_order(u[order], v[order], key[order])]
        return null_mutual_information(cell[o], k[o], w[o], 16, 36, seed, 40).values

    first = run(np.arange(n))
    np.testing.assert_array_equal(first, run(np.arange(n)))
    np.testing.assert_array_equal(first, run(np.random.default_rng(77).permutation(n)))

    base = direction_matrix(cell, k, w, 16)
    lengths_changed = False
    for shuffled in permute_cells(cell, seed, 10):
        m = direction_matrix(shuffled, k, w, 16)
        assert m.sum() == pytest.approx(w.sum(), rel=1e-12)
        np.testing.assert_allclose(m.sum(axis=0), base.sum(axis=0), rtol=1e-12)
        np.testing.assert_array_equal(np.bincount(shuffled, minlength=16), np.bincount(cell))
        lengths_changed |= not np.allclose(m.sum(axis=1), base.sum(axis=1))
    assert lengths_changed


def test_f08_negative_excess_is_allowed():
    # 每格方向組成完全相同，實際 I = 0，重排平均為正，差值必為負
    cell = np.repeat(np.arange(4), 8)
    theta = np.tile([0.0, 90.0], 16)
    w = np.ones(32)
    d = solve(theta, w, cell, 4)
    null = null_mutual_information(cell, bin_edges(theta), w, 4, 36, 1, 50)
    assert d.mi == pytest.approx(0, abs=TOL)
    assert null.excess(d.mi) < 0
    assert null.q025 <= null.mean <= null.q975


# --- 其他守恆與空值 ---------------------------------------------------------------------


def test_empty_matrix_returns_none_not_zero():
    assert decompose(np.zeros((16, 36))) is None


def test_empty_cells_are_nan_and_do_not_contribute():
    d = solve([0.0, 90.0], [1.0, 1.0], [0, 3], 5)
    assert np.isnan(d.h_cell[[1, 2, 4]]).all()
    assert d.contribution[[1, 2, 4]].tolist() == [0, 0, 0]
    assert d.mi == pytest.approx(LN(2), abs=TOL)


def test_effective_n():
    out = effective_n([0, 0, 1, 1], [1, 1, 1, 3], 3)
    assert out[:2] == pytest.approx([2.0, 16 / 10])
    assert np.isnan(out[2])


def test_verify_raises_on_tampered_matrix():
    m = direction_matrix([0], bin_edges([0.0]), [1.0], 1)
    m[0, 5] += 0.5
    with pytest.raises(NumericCheckError, match="不對稱"):
        verify(decompose(m), m, float(m.sum()))
