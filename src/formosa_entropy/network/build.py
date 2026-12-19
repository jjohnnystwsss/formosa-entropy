"""以 OSMnx 把道路 XML 變成無向路段表（規格 3.2）。圖只簡化一次，投影只用在幾何副本。"""

from __future__ import annotations

import math
from dataclasses import dataclass
from pathlib import Path

import geopandas as gpd
import networkx as nx
import numpy as np
import osmnx as ox
import pandas as pd
from pyproj import Transformer

from ..config import Station, StudyConfig
from ..errors import SourceError
from .assign import inside

VALID = "valid"
SHORT = "short"
STATES = (VALID, SHORT, "self_loop", "invalid_geometry", "invalid_length", "invalid_bearing")


@dataclass
class Network:
    undirected: nx.MultiGraph
    edges: gpd.GeoDataFrame  # 全部無向路段，含經緯度與投影後的中點
    stats: dict


def _flat(value) -> list:
    return list(value) if isinstance(value, (list, tuple, set)) else [value]


def inclusion_state(row_u, row_v, geometry, length, bearing, min_length_m: float) -> str:
    """每條路段恰好一個狀態，判斷順序固定。長度等於門檻者納入。"""
    if row_u == row_v:
        return "self_loop"
    if geometry is None or geometry.is_empty or geometry.geom_type != "LineString":
        return "invalid_geometry"
    if length is None or not math.isfinite(length) or length <= 0:
        return "invalid_length"
    if bearing is None or not math.isfinite(bearing):
        return "invalid_bearing"
    return VALID if length >= min_length_m else SHORT


def edge_table(undirected: nx.MultiGraph, study: StudyConfig) -> gpd.GeoDataFrame:
    """保留圖的原始邊順序，附上狀態與 EPSG:3826 中點。"""
    lonlat = ox.convert.graph_to_gdfs(undirected, nodes=False, fill_edge_geometry=True)
    bearing = lonlat["bearing"] if "bearing" in lonlat else pd.Series(np.nan, lonlat.index)
    projected = lonlat.to_crs(study.analysis_crs).reset_index()
    table = gpd.GeoDataFrame(
        {
            "edge_order": np.arange(len(projected), dtype=np.int64),
            "u": projected["u"].astype("int64"),
            "v": projected["v"].astype("int64"),
            "key": projected["key"].astype("int64"),
            "osmid_list": [[int(x) for x in _flat(o)] for o in projected["osmid"]],
            "highway": [";".join(sorted(str(x) for x in _flat(h))) for h in projected["highway"]],
            "length_m": projected["length"].astype("float64"),
            "bearing_deg": bearing.to_numpy(dtype=np.float64),
        },
        geometry=projected.geometry,
        crs=study.analysis_crs,
    )
    table["lonlat"] = lonlat.geometry.to_numpy()
    table["inclusion_state"] = [
        inclusion_state(u, v, g, length, b, study.min_length_m)
        for u, v, g, length, b in zip(
            table["u"],
            table["v"],
            table.geometry,
            table["length_m"],
            table["bearing_deg"],
            strict=True,
        )
    ]
    has_line = ~table["inclusion_state"].eq("invalid_geometry")
    mid = table.geometry[has_line].interpolate(0.5, normalized=True)
    table["mid_x"] = mid.x.reindex(table.index)
    table["mid_y"] = mid.y.reindex(table.index)
    return table


def load_network(xml: Path, study: StudyConfig) -> Network:
    try:
        directed = ox.graph.graph_from_xml(xml, bidirectional=True, simplify=True, retain_all=True)
    except (ox._errors.InsufficientResponseError, ValueError) as exc:
        raise SourceError(f"{xml.name} 無法建圖：{exc}") from exc
    directed = ox.bearing.add_edge_bearings(directed)
    undirected = ox.convert.to_undirected(directed)
    table = edge_table(undirected, study)
    stats = {
        "directed_edges_simplified": directed.number_of_edges(),
        "undirected_edges": undirected.number_of_edges(),
        "nodes": undirected.number_of_nodes(),
        "connected_components": nx.number_connected_components(undirected),
        "edges_by_state": {
            s: int(n) for s, n in table["inclusion_state"].value_counts().sort_index().items()
        },
    }
    return Network(undirected, table, stats)


def station_xy(station: Station, study: StudyConfig) -> tuple[float, float]:
    to_metres = Transformer.from_crs(study.geographic_crs, study.analysis_crs, always_xy=True)
    x, y = to_metres.transform(station.lon, station.lat)
    return float(x), float(y)


def station_edges(table: gpd.GeoDataFrame, station: Station, study: StudyConfig):
    """中點落在最大視窗內的路段，附相對站點的 dx、dy。"""
    x0, y0 = station_xy(station, study)
    dx, dy = table["mid_x"] - x0, table["mid_y"] - y0
    keep = inside(dx, dy, max(study.window_side_m))
    out = table.loc[keep].copy()
    out.insert(0, "station_code", station.code)
    out["dx_m"], out["dy_m"] = dx[keep], dy[keep]
    return out.drop(columns=["mid_x", "mid_y"])


def osmnx_entropy(
    undirected: nx.MultiGraph, edges: pd.DataFrame, study: StudyConfig, side_m: float
) -> dict | None:
    """在同一批無向邊上呼叫 OSMnx 公開函式。反向由 OSMnx 自己補，不手動複製。"""
    sel = edges[edges["inclusion_state"].eq(VALID) & inside(edges["dx_m"], edges["dy_m"], side_m)]
    if sel.empty:
        return None
    keys = list(zip(sel["u"], sel["v"], sel["key"], strict=True))
    sub = undirected.edge_subgraph(keys).copy()
    h = ox.bearing.orientation_entropy(
        sub, num_bins=study.bins, min_length=study.min_length_m, weight="length"
    )
    return {"n_edges": sub.number_of_edges(), "h_nats": float(h)}


def curve_segments(edges: gpd.GeoDataFrame) -> pd.DataFrame:
    """把折線拆成相鄰頂點的短線，算各段真北方位與球面距離（規格第 7 節「彎道」）。

    方位與距離都用 OSMnx 的球面公式，直線路段因此得到和基準完全相同的方位。
    """
    parts = []
    for row in edges.itertuples():
        xy = np.asarray(row.lonlat.coords, dtype=np.float64)[:, :2]
        lon1, lat1, lon2, lat2 = xy[:-1, 0], xy[:-1, 1], xy[1:, 0], xy[1:, 1]
        length = np.atleast_1d(ox.distance.great_circle(lat1, lon1, lat2, lon2))
        keep = length > 0
        if not keep.any():
            continue
        bearing = np.atleast_1d(ox.bearing.calculate_bearing(lat1, lon1, lat2, lon2))
        share = length[keep] / length[keep].sum()
        parts.append(
            pd.DataFrame(
                {
                    "station_code": row.station_code,
                    "edge_order": row.edge_order,
                    "seq": np.flatnonzero(keep),
                    "bearing_deg": bearing[keep],
                    "share": share,
                }
            )
        )
    columns = ["station_code", "edge_order", "seq", "bearing_deg", "share"]
    return pd.concat(parts, ignore_index=True) if parts else pd.DataFrame(columns=columns)
