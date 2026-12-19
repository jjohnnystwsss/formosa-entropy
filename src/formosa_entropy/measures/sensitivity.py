"""基準與敏感度變體（規格第 7 節）。一次只改一個因素，不做任意組合。"""

from __future__ import annotations

from dataclasses import dataclass
from itertools import combinations

import numpy as np
import pandas as pd

from ..config import StudyConfig
from ..network.assign import Grid, assign_cells, inside
from .decompose import decompose, effective_n, verify
from .orientation import bin_edges, direction_matrix, opposite_bin_disputes
from .permutation import null_mutual_information, stable_order, station_seed

PRIMARY = "primary"
HALF_SHIFT = "grid_half_shift"


@dataclass(frozen=True)
class Variant:
    variant_id: str
    side_m: int
    label: str
    bins: int
    min_length_m: float
    offset_deg: float = 0.0
    shifted: bool = False
    weight: str = "length"
    curve: bool = False
    margin: str = "base"
    permute: bool = False


def variants(study: StudyConfig, sensitivity: bool) -> list[Variant]:
    main = study.primary_side_m
    base = {"bins": study.bins, "min_length_m": study.min_length_m}

    def at_main(variant_id: str, label: str, **change) -> Variant:
        return Variant(variant_id, main, label, **{**base, **change})

    out = [
        Variant(PRIMARY, side, f"基準，邊長 {side / 1000:g} km", **base, permute=side == main)
        for side in study.window_side_m
    ]
    if not sensitivity:
        return out
    out.append(at_main(HALF_SHIFT, "格線平移半格", shifted=True, permute=True))
    out.append(at_main("weight_count", "每條路段等權重", weight="count"))
    for b in study.sensitivity.bins:
        out.append(at_main(f"bins_{b}", f"{b} 個方向箱", bins=b))
    off = study.sensitivity.bearing_offset_deg
    out.append(at_main(f"bearing_offset_{off:g}", f"所有方位加 {off:g}°", offset_deg=off))
    for m in study.sensitivity.min_length_m:
        out.append(at_main(f"min_length_{m:g}", f"最短路段 {m:g} m", min_length_m=m))
    out.append(at_main("curve_segments", "彎道拆成短線算方位", curve=True))
    tag = round(study.check_margin_deg * 1000)
    label = f"取料範圍擴為 ±{study.check_margin_deg:g}°"
    out.append(at_main(f"extract_margin_{tag:03d}", label, margin="check"))
    return out


@dataclass
class Result:
    summary: dict
    cells: pd.DataFrame
    bins: pd.DataFrame
    permutations: pd.DataFrame | None
    checks: dict


def usable(edges: pd.DataFrame, min_length_m: float) -> pd.Series:
    """短邊門檻在這裡才套用，門檻為 0 時仍排除自環、零長度與無效方位。"""
    return edges["inclusion_state"].isin(["valid", "short"]) & (edges["length_m"] >= min_length_m)


def evaluate(
    code: str, edges: pd.DataFrame, segments: pd.DataFrame, v: Variant, study: StudyConfig
) -> Result:
    grid = Grid(v.side_m, study.grid_m, v.shifted)
    sel = edges[usable(edges, v.min_length_m) & inside(edges["dx_m"], edges["dy_m"], v.side_m)]
    sel = sel.iloc[stable_order(sel["u"], sel["v"], sel["key"])]
    key = {"station_code": code, "side_m": v.side_m, "variant_id": v.variant_id}
    n, n_cells = len(sel), grid.n_cells
    length = sel["length_m"].to_numpy(dtype=np.float64)
    weight = length if v.weight == "length" else np.ones(n)
    cell = assign_cells(sel["dx_m"], sel["dy_m"], grid)[0]

    if v.curve:
        # 只重分方位：每條邊的總權重與格號都不變，按短線長度占比拆開
        position = pd.Series(np.arange(n), index=sel["edge_order"].to_numpy())
        seg = segments[segments["edge_order"].isin(position.index)]
        at = position.loc[seg["edge_order"]].to_numpy()
        bearing, m_weight = seg["bearing_deg"].to_numpy(), weight[at] * seg["share"].to_numpy()
        m_cell = cell[at]
    else:
        bearing, m_weight, m_cell = sel["bearing_deg"].to_numpy(dtype=np.float64), weight, cell
    k = bin_edges(bearing, v.bins, v.offset_deg)
    matrix = direction_matrix(m_cell, k, m_weight, n_cells, v.bins)
    d = decompose(matrix)

    n_edges = np.bincount(cell, minlength=n_cells)
    n_eff = effective_n(cell, weight, n_cells)
    road = np.bincount(cell, weights=length, minlength=n_cells)
    sparse = (n_edges > 0) & (n_eff < study.sparse_n_eff)
    checks: dict = {}
    null = None
    if d is not None:
        checks = verify(d, matrix, float(weight.sum()))
        disputed = opposite_bin_disputes(bearing, v.bins, v.offset_deg)
        if disputed.size:
            checks["opposite_bin_disputes"] = [
                {"row": int(i), "bearing_deg": float(bearing[i])} for i in disputed
            ]
        if v.permute:
            null = null_mutual_information(
                m_cell,
                k,
                m_weight,
                n_cells,
                v.bins,
                station_seed(study.seed, code),
                study.permutations,
            )
    status = "empty" if d is None else "low_support" if n < study.low_support_edges else "ok"

    summary = {
        **key,
        "n_edges": n,
        "length_km": float(length.sum()) / 1000.0,
        "nonempty_cells": int((n_edges > 0).sum()),
        "sparse_cells": int(sparse.sum()),
        "h_nats": d.h if d else None,
        "local_h_nats": d.h_local if d else None,
        "mi_nats": d.mi if d else None,
        "null_mean": null.mean if null else None,
        "null_q025": null.q025 if null else None,
        "null_q975": null.q975 if null else None,
        "excess_nats": null.excess(d.mi) if null else None,
        "status": status,
        "n_bins": v.bins,
        "h_over_ln_bins": d.h / np.log(v.bins) if d else None,
        "weight_unit": "m" if v.weight == "length" else "count",
    }

    ids = np.arange(n_cells)
    mass = matrix.sum(axis=1)
    cells = pd.DataFrame(
        {
            **key,
            "cell_id": ids,
            "row": ids // grid.n_side,
            "col": ids % grid.n_side,
            "n_edges": n_edges,
            "n_eff": n_eff,
            "road_m": road,
            "mass_share": d.p_cell if d else np.full(n_cells, np.nan),
            "h_cell": d.h_cell if d else np.full(n_cells, np.nan),
            "contribution": d.contribution if d else np.full(n_cells, np.nan),
            "sparse": sparse,
            # 正反向對稱，只在前半圈取最大箱；並列時取角度較小者
            "dominant_bin": pd.array(
                np.where(mass > 0, matrix[:, : v.bins // 2].argmax(axis=1), -1), dtype="Int64"
            ),
        }
    )
    cells.loc[mass <= 0, "dominant_bin"] = pd.NA
    total = matrix.sum()
    with np.errstate(invalid="ignore", divide="ignore"):
        share = np.vstack([matrix.sum(axis=0) / total, matrix / mass[:, None]])
    bins = pd.DataFrame(
        {
            **key,
            "scope": np.repeat(["global", "cell"], [v.bins, v.bins * n_cells]),
            "cell_id": pd.array([pd.NA] * v.bins + np.repeat(ids, v.bins).tolist(), dtype="Int64"),
            "bin_id": np.tile(np.arange(v.bins), n_cells + 1),
            "center_deg": np.tile(np.arange(v.bins) * (360.0 / v.bins), n_cells + 1),
            "weight": np.concatenate([matrix.sum(axis=0), matrix.ravel()]),
            "share": share.ravel(),
        }
    )
    perms = None
    if null is not None:
        perms = pd.DataFrame(
            {
                "station_code": code,
                "variant_id": v.variant_id,
                "replicate_id": np.arange(len(null.values)),
                "seed": station_seed(study.seed, code),
                "mi_nats": null.values,
            }
        )
    return Result(summary, cells, bins, perms, checks)


def compare(summary: pd.DataFrame, study: StudyConfig) -> pd.DataFrame:
    """成對差值 delta = A − B 在基準與變體間是否變號。

    每個變體都和主窗基準比。``mi_vs_excess`` 比的是同一設定下換統計量後的排序。
    比較 H 時各分箱數的 ln B 相同因子不影響正負號，所以直接用 nat；normalized 差另列。
    """
    main = study.primary_side_m
    table = summary.set_index(["variant_id", "side_m", "station_code"]).sort_index()
    codes = sorted(summary["station_code"].unique())
    settings = list(dict.fromkeys(zip(summary["variant_id"], summary["side_m"], strict=True)))
    rows = []

    def value(variant: str, side: int, code: str, column: str) -> float:
        x = table.loc[(variant, side, code), column]
        return float("nan") if x is None else float(x)

    def add(metric, variant, side, a, b, base, other) -> None:
        both = np.isfinite(base) and np.isfinite(other)
        rows.append(
            {
                "metric": metric,
                "variant_id": variant,
                "side_m": side,
                "station_a": a,
                "station_b": b,
                "delta_baseline": base,
                "delta_variant": other,
                "ordering_flip": bool(base * other < 0) if both else None,
                "small_gap": bool(min(abs(base), abs(other)) < study.small_gap_nats)
                if both
                else None,
            }
        )

    for a, b in combinations(codes, 2):

        def delta(variant: str, side: int, column: str, a=a, b=b) -> float:
            return value(variant, side, a, column) - value(variant, side, b, column)

        for metric, column in (("h", "h_nats"), ("mi", "mi_nats"), ("excess", "excess_nats")):
            base = delta(PRIMARY, main, column)
            for variant, side in settings:
                if (variant, side) == (PRIMARY, main):
                    continue
                other = delta(variant, side, column)
                if metric == "excess" and not np.isfinite(other):
                    continue
                add(metric, variant, side, a, b, base, other)
        add(
            "mi_vs_excess",
            PRIMARY,
            main,
            a,
            b,
            delta(PRIMARY, main, "mi_nats"),
            delta(PRIMARY, main, "excess_nats"),
        )
    order = ["metric", "variant_id", "side_m", "station_a", "station_b"]
    return pd.DataFrame(rows).sort_values(order, ignore_index=True)
