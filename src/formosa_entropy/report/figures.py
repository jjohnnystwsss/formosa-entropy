"""有署名的點陣街道圖。只輸出 PNG，不輸出可重建路網的向量資料。"""

from __future__ import annotations

import io
from pathlib import Path

import matplotlib

matplotlib.use("Agg")

import geopandas as gpd
import matplotlib.pyplot as plt
import numpy as np
from matplotlib.collections import LineCollection
from PIL import Image
from PIL.PngImagePlugin import PngInfo

from ..measures.orientation import bin_edges
from ..network.assign import inside

# 方位以 90 度為一輪，九個 10 度箱。相鄰色明暗交錯，色覺差異者仍能分辨相鄰兩箱。
AXIS_COLORS = (
    "#1f4e9e",
    "#0097b5",
    "#1f7a3d",
    "#8fb31a",
    "#a86500",
    "#f08a3c",
    "#b3262e",
    "#dd62ac",
    "#6237ad",
)
INK = "#1c2b36"
# 線型版把九箱併成三組：接近正南北／東西、其餘兩段斜向
LINE_FAMILIES = (
    ("solid", (8, 0, 1), "-"),
    ("dashed", (2, 3, 4), (0, (5, 2.2))),
    ("dotted", (5, 6, 7), (0, (1.1, 1.5))),
)
MAP_PX = 1200
STRIP_PX = 110
ATTRIBUTION = "© OpenStreetMap contributors, ODbL 1.0, openstreetmap.org/copyright"
SYNTHETIC = "Synthetic network. Not a real place."
WIDTHS = {"trunk": 2.6, "primary": 2.4, "secondary": 2.0, "tertiary": 1.7}


def axis_bin(bearing_deg) -> np.ndarray:
    """36 箱的箱號折進 90 度，地圖用色因此和玫瑰圖逐箱一致。"""
    return bin_edges(bearing_deg, 36) % 9


def _line_width(highway: str, side_m: int) -> float:
    base = max((w for k, w in WIDTHS.items() if k in highway.split(";")), default=1.35)
    return base * {2000: 1.5, 4000: 1.0}.get(side_m, 0.75)


def draw_map(
    edges: gpd.GeoDataFrame,
    station_xy: tuple[float, float],
    side_m: int,
    style: str,
    path: Path,
    credit: str,
    title: str,
) -> None:
    """畫出某視窗內有計入基準統計的路段，並把署名、比例尺與北向燒進圖底。"""
    sel = edges[edges["inclusion_state"].eq("valid") & inside(edges["dx_m"], edges["dy_m"], side_m)]
    x0, y0 = station_xy
    half = side_m / 2.0
    height = MAP_PX + STRIP_PX
    fig = plt.figure(figsize=(MAP_PX / 100, height / 100), dpi=100, facecolor="white")
    ax = fig.add_axes((0, STRIP_PX / height, 1, MAP_PX / height))
    ax.set(xlim=(-half, half), ylim=(-half, half), aspect="equal")
    ax.axis("off")
    lines = [np.asarray(g.coords)[:, :2] - (x0, y0) for g in sel.geometry]
    widths = np.array([_line_width(h, side_m) for h in sel["highway"]])
    axis = axis_bin(sel["bearing_deg"]) if len(sel) else np.array([], dtype=int)

    def add(mask: np.ndarray, color: str, linestyle) -> None:
        if mask.any():
            ax.add_collection(
                LineCollection(
                    [lines[i] for i in np.flatnonzero(mask)],
                    linewidths=widths[mask],
                    colors=color,
                    linestyles=[linestyle],
                    capstyle="butt" if linestyle != "-" else "round",
                )
            )

    if style == "color":
        for k, color in enumerate(AXIS_COLORS):
            add(axis == k, color, "-")
    else:
        for _, members, linestyle in LINE_FAMILIES:
            add(np.isin(axis, members), INK, linestyle)
    ax.plot(0, 0, "o", ms=13, mfc="white", mec=INK, mew=3, zorder=5)

    strip = fig.add_axes((0, 0, 1, STRIP_PX / height))
    strip.set(xlim=(0, MAP_PX), ylim=(0, STRIP_PX))
    strip.axis("off")
    strip.plot([0, MAP_PX], [STRIP_PX - 1, STRIP_PX - 1], color=INK, lw=1)
    bar_m = 500 if side_m <= 2000 else 1000
    bar_px = bar_m / side_m * MAP_PX
    strip.plot([20, 20 + bar_px], [72, 72], color=INK, lw=4, solid_capstyle="butt")
    strip.text(32 + bar_px, 72, f"{bar_m} m", fontsize=19, va="center", color=INK)
    strip.text(
        MAP_PX - 20, 72, "N ↑ (TM2 grid north)", fontsize=19, va="center", ha="right", color=INK
    )
    strip.text(20, 25, credit, fontsize=19, va="center", color=INK)

    buffer = io.BytesIO()
    fig.savefig(buffer, format="png", dpi=100, metadata={"Software": None})
    plt.close(fig)
    buffer.seek(0)
    info = PngInfo()
    info.add_text("Title", title)
    info.add_itxt("Copyright", credit)
    image = Image.open(buffer).convert("RGB").quantize(colors=96, method=Image.Quantize.MEDIANCUT)
    image.save(path, format="PNG", optimize=True, pnginfo=info)


def image_credit(path: Path) -> str | None:
    with Image.open(path) as im:
        im.load()
        return im.info.get("Copyright")
