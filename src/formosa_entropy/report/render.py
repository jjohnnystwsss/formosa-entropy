"""組裝靜態圖集：彙總 JSON／CSV、有署名的點陣圖、HTML。不放任何可重建路網的資料。"""

from __future__ import annotations

import shutil
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
from jinja2 import Environment, FileSystemLoader, StrictUndefined, select_autoescape

from .. import REPOSITORY
from ..errors import SourceError
from ..manifest import read_json, replace_dir, write_json
from ..measures.sensitivity import HALF_SHIFT, PRIMARY
from ..network.assign import Grid, inside
from ..pipeline import TABLES, dumps, load_manifest, read_table, study_from_manifest
from ..synthetic import opening_scenarios
from .figures import (
    ATTRIBUTION,
    AXIS_COLORS,
    LINE_FAMILIES,
    MAP_PX,
    STRIP_PX,
    SYNTHETIC,
    axis_bin,
    draw_map,
)

HERE = Path(__file__).parent
DEFAULT_PAIR = ("1210", "4220")
NOTE_STATIONS = ("1000", "4220")


def _none(x):
    """CSV 的空值轉成 None，其餘轉成 Python 原生型別。"""
    if x is None or x is pd.NA or (isinstance(x, float) and np.isnan(x)):
        return None
    return x.item() if isinstance(x, np.generic) else x


def _records(frame: pd.DataFrame) -> list[dict]:
    return [{k: _none(v) for k, v in row.items()} for row in frame.to_dict("records")]


def opening_payload() -> list[dict]:
    out = []
    for s in opening_scenarios():
        d, _ = s.decomposition()
        out.append(
            {
                "key": s.key,
                "title": s.title,
                "h": d.h,
                "h_local": d.h_local,
                "mi": abs(d.mi) if abs(d.mi) < 1e-12 else d.mi,
                "h_cell": d.h_cell.tolist(),
                "shares": d.p_bin[:18].tolist(),
                "segments": [
                    [
                        s_.cell,
                        int(axis_bin([s_.bearing])[0]),
                        *np.round([s_.x1, s_.y1, s_.x2, s_.y2], 5).tolist(),
                    ]
                    for s_ in s.segments
                ],
            }
        )
    return out


def _setting_payload(run: Path, study) -> dict:
    """畫面可切換的設定：各尺度基準，以及主窗半格平移。半圈分布足以還原整圈。"""
    cells = read_table(run, "cells.csv")
    bins = read_table(run, "bins.csv")
    summary = read_table(run, "summary.csv")
    shown = summary[summary["variant_id"].isin([PRIMARY, HALF_SHIFT])]
    half = study.bins // 2
    out = {}
    key = ["station_code", "side_m", "variant_id"]
    cell_groups = dict(tuple(cells.groupby(key)))
    bin_groups = dict(tuple(bins.groupby(key)))
    for row in shown.itertuples():
        k = (row.station_code, row.side_m, row.variant_id)
        grid = Grid(row.side_m, study.grid_m, row.variant_id == HALF_SHIFT)
        b = bin_groups[k]
        b = b[b["bin_id"] < half]
        share = b[b["scope"].eq("cell")]["share"].to_numpy().reshape(grid.n_cells, half)
        out["|".join(map(str, k))] = {
            "n_side": grid.n_side,
            "shares": [_none(x) for x in b[b["scope"].eq("global")]["share"]],
            "cells": [
                {
                    "bounds": grid.bounds(c.row, c.col),
                    "row": c.row,
                    "col": c.col,
                    "n_edges": c.n_edges,
                    "n_eff": _none(c.n_eff),
                    "road_m": c.road_m,
                    "mass_share": _none(c.mass_share),
                    "h_cell": _none(c.h_cell),
                    "contribution": _none(c.contribution),
                    "sparse": bool(c.sparse),
                    "dominant_bin": _none(c.dominant_bin),
                    "shares": [_none(x) for x in share[c.cell_id]],
                }
                for c in cell_groups[k].itertuples()
            ],
        }
    return out


def axis_share(
    edges: pd.DataFrame, low: float, high: float, box: tuple[float, float, float, float]
) -> float:
    """方位除以 90 度的餘數落在 [low, high) 的路長占比。box 為相對站點公尺的半開範圍。"""
    x0, y0, x1, y1 = box
    sel = edges[
        edges["inclusion_state"].eq("valid")
        & edges["dx_m"].between(x0, x1, inclusive="left")
        & edges["dy_m"].between(y0, y1, inclusive="left")
    ]
    rest = np.mod(sel["bearing_deg"], 90.0)
    hit = (rest >= low) & (rest < high) if low < high else (rest >= low) | (rest < high)
    return float(sel.loc[hit, "length_m"].sum() / sel["length_m"].sum())


def note_figures(edges: gpd.GeoDataFrame) -> dict:
    """兩篇地方筆記引用的數字，全部由路段表現算，不寫死在模板。"""
    window = (-2000, -2000, 2000, 2000)
    tp = edges[edges["station_code"].eq("1000")]
    tn = edges[edges["station_code"].eq("4220")]
    near = tp[tp["inclusion_state"].eq("valid") & inside(tp["dx_m"], tp["dy_m"], 4000)]
    rest = np.floor(np.mod(near["bearing_deg"], 90.0)).astype(int)
    fine = np.bincount(rest, weights=near["length_m"], minlength=90)
    return {
        "tp_peak": 8 + int(fine[8:23].argmax()),  # 8° 到 22° 之間最長的 1° 箱
        "tp_north": axis_share(tp, 88, 5, window),
        "tp_tilt": axis_share(tp, 13, 17, window),
        "tp_tilt_sw": axis_share(tp, 13, 17, (-1000, -1000, 0, 0)),
        "tp_north_east": axis_share(tp, 88, 5, (1000, 0, 2000, 2000)),
        "tn_west": axis_share(tn, 10, 25, (-2000, 0, -1000, 1000)),
        "tn_southwest": axis_share(tn, 85, 5, (-2000, -2000, -1000, -1000)),
        "tn_southeast": axis_share(tn, 35, 55, (1000, -2000, 2000, -1000)),
        "tn_northeast": axis_share(tn, 50, 70, (1000, 1000, 2000, 2000)),
    }


def english_summary(rows: dict, stations: list[dict], pair: list[str], main: int) -> dict:
    """英文頁的重排圖與敘述要點。哪一站較高由資料決定，不寫死在模板。"""
    table = [(s, rows[s["code"], main, PRIMARY]) for s in stations]
    table = [(s, r) for s, r in table if r["null_mean"] is not None]
    top = max(r["mi_nats"] for _, r in table)
    scale = float(np.ceil(top * 11) / 10)

    def best(field: str, pick=max) -> str:
        return pick(table, key=lambda x: x[1][field])[0]["name_en"]

    first, second = (rows[c, main, PRIMARY] for c in pair)
    return {
        "scale": scale,
        "ticks": [round(t, 1) for t in np.arange(0, scale + 1e-9, 0.2 if scale > 0.6 else 0.1)],
        "rows": [
            {
                "name": s["name_en"],
                "r": r,
                "low": 100 * r["null_q025"] / scale,
                "width": 100 * (r["null_q975"] - r["null_q025"]) / scale,
                "mean": 100 * r["null_mean"] / scale,
                "mi": 100 * r["mi_nats"] / scale,
            }
            for s, r in table
        ],
        "all_above": all(r["mi_nats"] > r["null_q975"] for _, r in table),
        "top_mi": best("mi_nats"),
        "top_excess": best("excess_nats"),
        "top_null": best("null_mean"),
        "fewest": best("n_edges", min),
        "order_changes": (first["mi_nats"] - second["mi_nats"])
        * (first["excess_nats"] - second["excess_nats"])
        < 0,
    }


def data_readme(real: bool, snapshot_date: str) -> str:
    """放在下載表旁邊的授權說明。ODbL 4.2 要求聲明出現在使用者會看的位置。"""
    if not real:
        return "Synthetic data generated by Formosa Entropy. No external sources.\n"
    return f"""Formosa Entropy summary tables

These files contain information derived from OpenStreetMap
(https://www.openstreetmap.org/copyright), extract by Geofabrik, current to {snapshot_date}.
(c) OpenStreetMap contributors. The files are made available under the Open Database
License (ODbL) 1.0: https://opendatacommons.org/licenses/odbl/1-0/

The method and code that derive them from the OpenStreetMap extract:
{REPOSITORY}

Station coordinates in manifest.json: Taiwan Railway Corporation, Ltd. [2024],
dataset 33425, Open Government Data License, version 1.0: https://data.gov.tw/license

summary.csv       one row per station, window and variant
cells.csv         one row per grid cell
bins.csv          one row per direction bin
permutations.csv  one row per shuffle
comparisons.csv   station pairs: difference and whether the order flips
summary.json      same values as summary.csv
manifest.json     source hash, settings and package versions
Entropies are in nats, lengths in metres unless the column name says km.
"""


def render(run: Path, out: Path) -> dict:
    manifest = load_manifest(run)
    if not manifest.get("analysis"):
        raise SourceError("這次建置還沒有分析結果，請先執行 fe analyze")
    study = study_from_manifest(manifest)
    quality = read_json(run / "quality.json")
    analysis = manifest["analysis"]
    codes = analysis["stations"]
    stations = [s for s in manifest["stations"] if s["code"] in codes]
    real = manifest["data_kind"] == "real"
    credit = ATTRIBUTION if real else SYNTHETIC
    edges = gpd.read_parquet(run / "edges.parquet")
    summary = read_table(run, "summary.csv")
    comparisons = read_table(run, "comparisons.csv")
    margin = quality["analysis"]["margin_check"]
    pair = [c for c in DEFAULT_PAIR if c in codes]
    pair = pair if len(pair) == 2 else (codes * 2)[:2]

    data = {
        "run_id": manifest["run_id"],
        "analysis_id": analysis["analysis_id"],
        "real": real,
        "partial": analysis["partial"],
        "sensitivity_complete": analysis["sensitivity_complete"],
        "stations": stations,
        "default_pair": pair,
        "sides": list(study.window_side_m),
        "primary_side": study.primary_side_m,
        "grid_m": study.grid_m,
        "n_bins": study.bins,
        "permutations": study.permutations,
        "sparse_n_eff": study.sparse_n_eff,
        "small_gap": study.small_gap_nats,
        "axis_colors": AXIS_COLORS,
        "line_family": [
            next(name for name, members, _ in LINE_FAMILIES if k in members) for k in range(9)
        ],
        "map_px": [MAP_PX, MAP_PX + STRIP_PX],
        "opening": opening_payload(),
        "variants": [
            {"id": v["variant_id"], "side": v["side_m"], "label": v["label"]}
            for v in analysis["variants"]
        ],
        "summary": _records(summary),
        "comparisons": _records(comparisons),
        "settings": _setting_payload(run, study),
        "boundary_sensitive": [c for c, m in margin.items() if m["boundary_sensitive"]],
    }
    env = Environment(
        loader=FileSystemLoader(HERE / "templates"),
        autoescape=select_autoescape(["html"]),
        undefined=StrictUndefined,
        trim_blocks=True,
        lstrip_blocks=True,
    )
    env.filters["f3"] = lambda x: "無" if x is None else f"{x:.3f}"
    env.filters["pct"] = lambda x: f"{x * 100:.0f}%"
    env.filters["n"] = lambda x: f"{x:,}"
    names = {s["code"]: s for s in stations}
    table = {(r["station_code"], r["side_m"], r["variant_id"]): r for r in data["summary"]}
    context = {
        "m": manifest,
        "q": quality,
        "study": study,
        "real": real,
        "stations": stations,
        "names": names,
        "rows": table,
        "main": study.primary_side_m,
        "margin": margin,
        "notes": note_figures(edges) if real and set(NOTE_STATIONS) <= set(codes) else None,
        "snapshot_date": (manifest["source"]["header_timestamp"] or "")[:10],
        "flips": {
            metric: {"n": int(g["ordering_flip"].eq(True).sum()), "of": len(g)}
            for metric, g in comparisons.groupby("metric")
        },
        "opening": data["opening"],
        "tables": TABLES,
        "repository": REPOSITORY,
        "pair": pair,
        "axis_colors": AXIS_COLORS,
        "en": english_summary(table, stations, pair, study.primary_side_m),
    }
    with replace_dir(out) as tmp:
        (tmp / "assets").mkdir()
        (tmp / "data").mkdir()
        (tmp / "maps").mkdir()
        for name in ("style.css", "app.js"):
            shutil.copyfile(HERE / "static" / name, tmp / "assets" / name)
        (tmp / "assets" / "data.js").write_text(
            f"window.FE_DATA = {dumps(data)};\n", encoding="utf-8"
        )
        for name in TABLES:
            shutil.copyfile(run / name, tmp / "data" / name)
        (tmp / "data" / "README.txt").write_text(
            data_readme(real, context["snapshot_date"]), encoding="utf-8"
        )
        write_json(tmp / "data" / "summary.json", data["summary"])
        public = {k: v for k, v in manifest.items() if k != "source"}
        public["source"] = {k: v for k, v in manifest["source"].items() if k != "retrieved"}
        write_json(tmp / "data" / "manifest.json", public)
        for s in stations:
            mine = edges[edges["station_code"].eq(s["code"])]
            xy = quality["station_xy_epsg3826"][s["code"]]
            for side in study.window_side_m:
                for style in ("color", "line"):
                    title = f"{s['name_en']} station, {side / 1000:g} km window, {style}"
                    draw_map(
                        mine,
                        xy,
                        side,
                        style,
                        tmp / "maps" / f"{s['code']}-{side}-{style}.png",
                        credit,
                        title,
                    )
        for page in ("index.html", "methods.html", "en.html"):
            html = env.get_template(page).render(**context, page=page)
            (tmp / page).write_text(html, encoding="utf-8")
    size = sum(p.stat().st_size for p in out.rglob("*") if p.is_file())
    return {
        "analysis_id": analysis["analysis_id"],
        "maps": len(list((out / "maps").glob("*.png"))),
        "size_mb": round(size / 1e6, 1),
        "open": str(out / "index.html"),
    }
