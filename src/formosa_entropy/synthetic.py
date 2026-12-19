"""自造資料：開場的三個合成情境，以及示範與測試用的小型路網 XML。全部不含真實道路。"""

from __future__ import annotations

import math
from dataclasses import dataclass
from pathlib import Path
from xml.sax.saxutils import quoteattr

import numpy as np

from .measures.decompose import Decomposition, decompose, verify
from .measures.orientation import bin_edges, direction_matrix

ROTATION_DEG = 30.0
_LATTICE_SPAN = 0.70  # 4 × 4 節點格網的邊長，旋轉 30 度後仍落在單位方格內
_SEGMENT = _LATTICE_SPAN / 3.0


@dataclass(frozen=True)
class Segment:
    cell: int
    bearing: float
    x1: float
    y1: float
    x2: float
    y2: float


@dataclass(frozen=True)
class Scenario:
    key: str
    title: str
    segments: tuple[Segment, ...]

    def decomposition(self, n_bins: int = 36) -> tuple[Decomposition, np.ndarray]:
        cell = np.array([s.cell for s in self.segments])
        k = bin_edges([s.bearing for s in self.segments], n_bins)
        weight = np.ones(len(self.segments))
        m = direction_matrix(cell, k, weight, 4, n_bins)
        d = decompose(m)
        assert d is not None
        verify(d, m, float(weight.sum()))
        return d, m


def _lattice(cell: int, cx: float, cy: float, nodes: int, rotation: float) -> list[Segment]:
    """以 (cx, cy) 為中心、nodes × nodes 個路口的方格網，方位由正北順時針算。"""
    span = (nodes - 1) * _SEGMENT
    rad = math.radians(rotation)

    def place(x: float, y: float) -> tuple[float, float]:
        # 順時針旋轉，與方位角方向一致
        return (
            cx + x * math.cos(rad) + y * math.sin(rad),
            cy - x * math.sin(rad) + y * math.cos(rad),
        )

    out = []
    for i in range(nodes):
        for j in range(nodes - 1):
            a, b = -span / 2 + i * _SEGMENT, -span / 2 + j * _SEGMENT
            # 南北向（旋轉前）
            p, q = place(a, b), place(a, b + _SEGMENT)
            out.append(Segment(cell, rotation % 180.0, *p, *q))
            # 東西向（旋轉前）
            p, q = place(b, a), place(b + _SEGMENT, a)
            out.append(Segment(cell, (rotation + 90.0) % 180.0, *p, *q))
    return out


def opening_scenarios() -> tuple[Scenario, Scenario, Scenario]:
    """規格 1.1 的三個情境。每格 24 段等長路段，四格面積相同。"""
    aligned: list[Segment] = []
    split: list[Segment] = []
    mixed: list[Segment] = []
    for cell in range(4):
        ox, oy = cell % 2, cell // 2
        aligned += _lattice(cell, ox + 0.5, oy + 0.5, 4, 0.0)
        split += _lattice(cell, ox + 0.5, oy + 0.5, 4, ROTATION_DEG if cell in (1, 2) else 0.0)
        flip = cell in (1, 2)
        cx_a, cx_b = (0.73, 0.35) if flip else (0.27, 0.65)
        mixed += _lattice(cell, ox + cx_a, oy + 0.74, 3, 0.0)
        mixed += _lattice(cell, ox + cx_b, oy + 0.35, 3, ROTATION_DEG)
    return (
        Scenario("aligned", "所有格網對齊", tuple(aligned)),
        Scenario("split", "半數格網轉 30°", tuple(split)),
        Scenario("mixed", "每格都混有四條軸", tuple(mixed)),
    )


# --- 示範城鎮 -------------------------------------------------------------------------

DEMO_STATIONS = (
    ("9001", "合成甲", "Synthetic A", 23.70, 119.90),
    ("9002", "合成乙", "Synthetic B", 23.95, 119.95),
)


class OsmXmlBuilder:
    """寫出最小的 OSM XML。節點以公尺座標給定，再用局部近似換成經緯度。"""

    def __init__(self) -> None:
        self._nodes: dict[int, tuple[float, float]] = {}
        self._ways: list[tuple[int, list[int], dict[str, str]]] = []

    def node(self, lat: float, lon: float) -> int:
        nid = len(self._nodes) + 1
        self._nodes[nid] = (lat, lon)
        return nid

    def node_m(self, origin: tuple[float, float], x: float, y: float) -> int:
        lat0, lon0 = origin
        lat = lat0 + y / 110_770.0
        lon = lon0 + x / (111_320.0 * math.cos(math.radians(lat0)))
        return self.node(round(lat, 7), round(lon, 7))

    def way(self, refs: list[int], **tags: str) -> int:
        wid = 1000 + len(self._ways)
        self._ways.append((wid, refs, {k.replace("__", ":"): v for k, v in tags.items()}))
        return wid

    def write(self, path: Path) -> Path:
        stamp = 'version="1" timestamp="2026-01-01T00:00:00Z"'
        lines = ['<?xml version="1.0" encoding="UTF-8"?>']
        lines.append('<osm version="0.6" generator="formosa-entropy-synthetic">')
        for nid, (lat, lon) in self._nodes.items():
            lines.append(f'  <node id="{nid}" {stamp} lat="{lat:.7f}" lon="{lon:.7f}"/>')
        for wid, refs, tags in self._ways:
            lines.append(f'  <way id="{wid}" {stamp}>')
            lines += [f'    <nd ref="{r}"/>' for r in refs]
            lines += [f"    <tag k={quoteattr(k)} v={quoteattr(v)}/>" for k, v in tags.items()]
            lines.append("  </way>")
        lines.append("</osm>")
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return path


def _add_patch(
    b: OsmXmlBuilder,
    origin: tuple[float, float],
    cx: float,
    cy: float,
    span: float,
    step: float,
    rotation: float,
    highway: str,
) -> None:
    n = int(span // step) + 1
    rad = math.radians(rotation)
    ids = {}
    for i in range(n):
        for j in range(n):
            x, y = -span / 2 + i * step, -span / 2 + j * step
            ids[i, j] = b.node_m(
                origin,
                cx + x * math.cos(rad) + y * math.sin(rad),
                cy - x * math.sin(rad) + y * math.cos(rad),
            )
    for i in range(n):
        b.way([ids[i, j] for j in range(n)], highway=highway)
        b.way([ids[j, i] for j in range(n)], highway=highway)


def write_demo_network(path: Path) -> Path:
    """兩座合成城鎮：甲由四個不同角度的格網拼成，乙全域同一角度再疊一條弧形路。"""
    b = OsmXmlBuilder()
    (*_, lat1, lon1), (*_, lat2, lon2) = DEMO_STATIONS
    rotations = {(-1, -1): 0.0, (1, -1): 30.0, (-1, 1): 45.0, (1, 1): 15.0}
    for (sx, sy), rot in rotations.items():
        _add_patch(b, (lat1, lon1), sx * 1500, sy * 1500, 2000, 125, rot, "residential")
    for sx in (-1, 1):
        for sy in (-1, 1):
            _add_patch(b, (lat2, lon2), sx * 1500, sy * 1500, 2600, 130, 10.0, "residential")
    arc = [
        b.node_m((lat2, lon2), 2500 * math.cos(math.radians(a)), 2500 * math.sin(math.radians(a)))
        for a in range(0, 361, 5)
    ]
    for start in range(0, len(arc) - 1, 12):
        b.way(arc[start : start + 13], highway="secondary", name="合成環線")
    # 會被過濾掉的道路，讓品質紀錄在示範中也有內容
    far = b.node_m((lat2, lon2), 400, 400)
    near = b.node_m((lat2, lon2), 900, 400)
    b.way([far, near], highway="footway")
    b.way([far, near], highway="residential", access="private")
    return b.write(path)
