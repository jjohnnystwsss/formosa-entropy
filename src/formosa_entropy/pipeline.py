"""build 與 analyze 兩個階段。兩者都先寫到暫存處，成功後才取代舊結果。"""

from __future__ import annotations

import json
import shutil
from dataclasses import dataclass
from pathlib import Path

import geopandas as gpd
import pandas as pd

from . import ALGORITHM_VERSION
from .config import RoadFilter, SensitivityConfig, Station, StudyConfig
from .errors import ConfigError, NumericCheckError, SourceError
from .manifest import (
    clean,
    code_version,
    dependency_versions,
    digest,
    dir_bytes,
    now_utc,
    read_json,
    replace_dir,
    write_json,
)
from .measures.sensitivity import PRIMARY, compare, evaluate, usable, variants
from .network.assign import inside
from .network.build import (
    VALID,
    curve_segments,
    load_network,
    osmnx_entropy,
    station_edges,
    station_xy,
)
from .network.extract import extract
from .sources.pbf import SourceFile, sha256_file

OSMNX_TOLERANCE = 1e-9
EDGE_COLUMNS = [
    "station_code",
    "edge_order",
    "u",
    "v",
    "key",
    "osmid_list",
    "highway",
    "length_m",
    "bearing_deg",
    "dx_m",
    "dy_m",
    "inclusion_state",
    "geometry",
]
TABLES = ("summary.csv", "cells.csv", "bins.csv", "permutations.csv", "comparisons.csv")


@dataclass(frozen=True)
class Inputs:
    source: SourceFile
    stations: list[Station]
    study: StudyConfig
    roads: RoadFilter
    snapshot: str
    data_kind: str  # "real" 或 "synthetic"
    source_meta: dict
    cache_root: Path


def _identity(i: Inputs) -> dict:
    """決定抽取與建圖結果的所有輸入。"""
    versions = dependency_versions()
    return {
        "source_sha256": i.source.sha256,
        "stations": [[s.code, s.lat, s.lon] for s in i.stations],
        "roads": {"include": i.roads.include_highway, "exclude": i.roads.exclude_tags},
        "margins": [i.study.extract_margin_deg, i.study.check_margin_deg],
        "osmnx": versions["osmnx"],
        "osmium": versions["osmium"],
        "algorithm": ALGORITHM_VERSION,
    }


def _cached_extract(i: Inputs, key: str) -> tuple[dict[float, Path], dict]:
    """抽取成果以快取鍵命名；XML 雜湊與紀錄不符就重抽。"""
    home = i.cache_root / f"extract-{key}"
    record = home / "extract.json"
    if record.exists():
        meta = read_json(record)
        paths = {float(m): home / e["file"] for m, e in meta["margins"].items()}
        if all(
            p.exists() and sha256_file(p) == meta["margins"][str(m)]["sha256"]
            for m, p in paths.items()
        ):
            return paths, {**meta, "reused": True}
    margins = [i.study.extract_margin_deg, i.study.check_margin_deg]
    with replace_dir(home) as tmp:
        extracts = extract(i.source.path, i.stations, i.roads, margins, tmp)
        meta = {
            "margins": {
                str(e.margin_deg): {
                    "file": e.xml.name,
                    "ways": e.n_ways,
                    "bytes": e.xml.stat().st_size,
                    "sha256": sha256_file(e.xml),
                    "stations": {c: v.as_dict() for c, v in e.counts.items()},
                }
                for e in extracts
            }
        }
        write_json(tmp / "extract.json", meta)
    paths = {float(m): home / e["file"] for m, e in meta["margins"].items()}
    return paths, {**meta, "reused": False}


def _window_states(edges: pd.DataFrame, study: StudyConfig) -> dict:
    out = {}
    for side in study.window_side_m:
        here = edges[inside(edges["dx_m"], edges["dy_m"], side)]
        out[str(side)] = {
            s: int(n) for s, n in here["inclusion_state"].value_counts().sort_index().items()
        }
    return out


def build(i: Inputs, out: Path) -> dict:
    study = i.study
    identity = _identity(i)
    cache_key = digest(identity)
    run_key = digest({"identity": identity, "study": study.as_dict(), "kind": i.data_kind})
    run_id = f"{i.snapshot}-{run_key}"
    xml, extract_meta = _cached_extract(i, cache_key)

    base = load_network(xml[study.extract_margin_deg], study)
    per_station = [station_edges(base.edges, s, study) for s in i.stations]
    osmnx = {
        s.code: {
            str(side): osmnx_entropy(base.undirected, e, study, side)
            for side in study.window_side_m
        }
        for s, e in zip(i.stations, per_station, strict=True)
    }
    edges = pd.concat(per_station, ignore_index=True)
    main = edges[inside(edges["dx_m"], edges["dy_m"], study.primary_side_m)]
    segments = curve_segments(main[main["inclusion_state"].eq(VALID)])
    base_stats = base.stats
    del base

    wide = load_network(xml[study.check_margin_deg], study)
    check = pd.concat([station_edges(wide.edges, s, study) for s in i.stations], ignore_index=True)
    check = check[inside(check["dx_m"], check["dy_m"], study.primary_side_m)]
    wide_stats = wide.stats
    del wide

    warnings = []
    if not i.source.fully_verified:
        warnings.append("來源檔未登記雜湊，只確認能完整讀取，無法排除剛好在區塊邊界截斷")
    for s in i.stations:
        counts = extract_meta["margins"][str(study.extract_margin_deg)]
        if counts["stations"][s.code]["ways_selected"] == 0:
            warnings.append(f"{s.code} 取料範圍內沒有候選道路")

    manifest = {
        "schema_version": 1,
        "run_id": run_id,
        "cache_key": cache_key,
        "snapshot": i.snapshot,
        "data_kind": i.data_kind,
        "built_at": now_utc(),
        "source": {
            **i.source_meta,
            "filename": i.source.path.name,
            "bytes": i.source.bytes,
            "sha256": i.source.sha256,
            "header_timestamp": i.source.header_timestamp,
            "hash_matches_registry": i.source.fully_verified,
        },
        "stations": [s.__dict__ for s in i.stations],
        "roads": identity["roads"],
        "study": study.as_dict(),
        "crs": {"geographic": study.geographic_crs, "analysis": study.analysis_crs},
        "versions": dependency_versions(),
        "code": code_version(),
        "ordering": "路段依 (u, v, key) 整數排序；表格依站碼、邊長、變體、格號、箱號排序",
        "seed_rule": "np.random.default_rng(seed + int(station_code))，每個設定各自重新起始",
        "warnings": warnings,
        "analysis": None,
    }
    quality = {
        "run_id": run_id,
        "extract": extract_meta["margins"],
        "topology": {
            str(study.extract_margin_deg): base_stats,
            str(study.check_margin_deg): wide_stats,
        },
        "edges_by_window": {
            s.code: _window_states(e, study) for s, e in zip(i.stations, per_station, strict=True)
        },
        "station_xy_epsg3826": {s.code: station_xy(s, study) for s in i.stations},
        "osmnx_reference": osmnx,
    }
    with replace_dir(out) as tmp:
        for name, frame in (("edges.parquet", edges), ("edges_check_margin.parquet", check)):
            gpd.GeoDataFrame(
                frame[EDGE_COLUMNS], geometry="geometry", crs=study.analysis_crs
            ).to_parquet(tmp / name, index=False)
        segments.to_parquet(tmp / "curve_segments.parquet", index=False)
        write_json(tmp / "manifest.json", manifest)
        write_json(tmp / "quality.json", quality)
    return {
        "run_id": run_id,
        "cache_reused": extract_meta["reused"],
        "cache_mb": round(dir_bytes(i.cache_root / f"extract-{cache_key}") / 1e6, 1),
        "edges": len(edges),
    }


def study_from_manifest(manifest: dict) -> StudyConfig:
    raw = dict(manifest["study"])
    sens = raw.pop("sensitivity")
    raw["stations"] = tuple(raw["stations"])
    raw["window_side_m"] = tuple(raw["window_side_m"])
    return StudyConfig(
        **raw,
        sensitivity=SensitivityConfig(
            bins=tuple(sens["bins"]),
            bearing_offset_deg=sens["bearing_offset_deg"],
            min_length_m=tuple(sens["min_length_m"]),
        ),
    )


def load_manifest(run: Path) -> dict:
    path = run / "manifest.json"
    if not path.exists():
        raise SourceError(f"{run} 還沒有建置結果，請先執行 fe build")
    return read_json(path)


def _margin_check(
    code: str, edges: pd.DataFrame, wide: pd.DataFrame, summary: pd.DataFrame, study: StudyConfig
) -> dict:
    """±0.05° 與 ±0.07° 的主窗差異，並抽查跨出主窗邊界的長邊（規格 3.1 第 4 點）。"""

    def window(table: pd.DataFrame) -> pd.DataFrame:
        here = inside(table["dx_m"], table["dy_m"], study.primary_side_m)
        return table[here & usable(table, study.min_length_m)]

    def identity(table: pd.DataFrame) -> list[tuple]:
        return [
            (min(u, v), max(u, v), tuple(sorted(o)), round(w, 3))
            for u, v, o, w in zip(
                table["u"], table["v"], table["osmid_list"], table["length_m"], strict=True
            )
        ]

    a, b = window(edges), window(wide)
    ida, idb = identity(a), identity(b)
    seta, setb = set(ida), set(idb)
    rows = summary.set_index(["station_code", "variant_id", "side_m"])
    tag = f"extract_margin_{round(study.check_margin_deg * 1000):03d}"
    main = study.primary_side_m
    h0, h1 = (rows.loc[(code, v, main), "h_nats"] for v in (PRIMARY, tag))
    len0, len1 = a["length_m"].sum(), b["length_m"].sum()
    half = main / 2.0
    minx, miny, maxx, maxy = (b.geometry.bounds[c] for c in ("minx", "miny", "maxx", "maxy"))
    mid = b.geometry.interpolate(0.5, normalized=True)
    x0, y0 = mid.x - b["dx_m"], mid.y - b["dy_m"]
    crossing = (minx - x0 < -half) | (maxx - x0 >= half) | (miny - y0 < -half) | (maxy - y0 >= half)
    longest = b[crossing].nlargest(5, "length_m")
    rel = float(abs(len1 - len0) / len0) if len0 else None
    dh = float(abs(h1 - h0))
    flagged = (
        rel is None or rel > study.margin_length_tolerance or (dh > study.margin_h_tolerance_nats)
    )
    return {
        "length_relative_difference": rel,
        "h_abs_difference_nats": dh,
        "edges_only_in_base": [list(x) for x in sorted(seta - setb)],
        "edges_only_in_check": [list(x) for x in sorted(setb - seta)],
        "longest_boundary_crossing_edges": [
            {
                "osmids": list(o),
                "length_m": float(w),
                "present_in_base": i in seta,
            }
            for o, w, i in zip(
                longest["osmid_list"], longest["length_m"], identity(longest), strict=True
            )
        ],
        "boundary_sensitive": bool(flagged),
    }


def analyze(run: Path, sensitivity: bool, only: list[str] | None = None) -> dict:
    manifest = load_manifest(run)
    quality = read_json(run / "quality.json")
    study = study_from_manifest(manifest)
    codes = sorted(study.stations)
    if only:
        if unknown := sorted(set(only) - set(codes)):
            raise ConfigError(f"這次建置不含站碼：{unknown}")
        codes = sorted(set(only))
    edges = gpd.read_parquet(run / "edges.parquet")
    wide = gpd.read_parquet(run / "edges_check_margin.parquet")
    segments = pd.read_parquet(run / "curve_segments.parquet")
    plan = variants(study, sensitivity)

    results = []
    for code in codes:
        tables = {
            "base": edges[edges["station_code"].eq(code)],
            "check": wide[wide["station_code"].eq(code)],
        }
        seg = segments[segments["station_code"].eq(code)]
        results += [evaluate(code, tables[v.margin], seg, v, study) for v in plan]

    key = ["station_code", "side_m", "variant_id"]
    summary = pd.DataFrame([r.summary for r in results]).sort_values(key, ignore_index=True)
    cells = pd.concat([r.cells for r in results]).sort_values([*key, "cell_id"])
    bins = pd.concat([r.bins for r in results])
    bins["_cell"] = bins["cell_id"].fillna(-1)
    bins = bins.sort_values([*key, "_cell", "bin_id"]).drop(columns="_cell")
    perm_parts = [r.permutations for r in results if r.permutations is not None]
    perms = (
        pd.concat(perm_parts).sort_values(["station_code", "variant_id", "replicate_id"])
        if perm_parts
        else pd.DataFrame(columns=["station_code", "variant_id", "replicate_id", "seed", "mi_nats"])
    )
    comparisons = (
        compare(summary, study)
        if len(codes) > 1
        else pd.DataFrame(
            columns=[
                "metric",
                "variant_id",
                "side_m",
                "station_a",
                "station_b",
                "delta_baseline",
                "delta_variant",
                "ordering_flip",
                "small_gap",
            ]
        )
    )

    # 基準設定逐一和建置時以 OSMnx 公開函式算出的值核對
    osmnx_errors = {}
    for row in summary[summary["variant_id"].eq(PRIMARY)].itertuples():
        ref = quality["osmnx_reference"][row.station_code][str(row.side_m)]
        if (ref is None) != (row.status == "empty"):
            raise NumericCheckError(f"{row.station_code}/{row.side_m} 與 OSMnx 的空值狀態不一致")
        if ref is None:
            continue
        error = abs(ref["h_nats"] - row.h_nats)
        osmnx_errors[f"{row.station_code}/{row.side_m}"] = error
        if ref["n_edges"] != row.n_edges or error > OSMNX_TOLERANCE:
            raise NumericCheckError(
                f"{row.station_code}/{row.side_m} 與 OSMnx 不符：差 {error:.3e} nat，"
                f"邊數 {row.n_edges} 對 {ref['n_edges']}"
            )
    checks = {}
    for r in results:
        s = r.summary
        checks[f"{s['station_code']}/{s['side_m']}/{s['variant_id']}"] = r.checks
    margin = {}
    if sensitivity:
        for code in codes:
            margin[code] = _margin_check(
                code,
                edges[edges["station_code"].eq(code)],
                wide[wide["station_code"].eq(code)],
                summary,
                study,
            )
    quality["analysis"] = {
        "osmnx_abs_error_nats": osmnx_errors,
        "osmnx_max_abs_error_nats": max(osmnx_errors.values(), default=None),
        "identity_checks": checks,
        "margin_check": margin,
    }

    partial = codes != sorted(study.stations)
    frames = dict(zip(TABLES, (summary, cells, bins, perms, comparisons), strict=True))
    staging = run / ".analysis.tmp"
    shutil.rmtree(staging, ignore_errors=True)
    staging.mkdir()
    try:
        for name, frame in frames.items():
            frame.to_csv(staging / name, index=False, lineterminator="\n")
        hashes = {name: sha256_file(staging / name) for name in TABLES}
        manifest["analysis"] = {
            "analysis_id": digest({"run_id": manifest["run_id"], "tables": hashes}),
            "analyzed_at": now_utc(),
            "stations": codes,
            "partial": partial,
            "sensitivity_complete": bool(sensitivity and not partial),
            "variants": [v.__dict__ for v in plan],
            "tables_sha256": hashes,
        }
        manifest["warnings"] = [
            w for w in manifest["warnings"] if not w.startswith("[analyze]")
        ] + [
            f"[analyze] {c} 邊界敏感：±{study.extract_margin_deg}° 與 "
            f"±{study.check_margin_deg}° 的差距超過門檻"
            for c, m in margin.items()
            if m["boundary_sensitive"]
        ]
        write_json(staging / "quality.json", quality)
        write_json(staging / "manifest.json", manifest)
        # manifest 最後換上，它記著其他檔案的雜湊
        for name in (*TABLES, "quality.json", "manifest.json"):
            (staging / name).replace(run / name)
    finally:
        shutil.rmtree(staging, ignore_errors=True)
    return clean(
        {
            "run_id": manifest["run_id"],
            "analysis_id": manifest["analysis"]["analysis_id"],
            "settings": len(summary),
            "partial": partial,
            "osmnx_max_abs_error_nats": quality["analysis"]["osmnx_max_abs_error_nats"],
            "ordering_flips": int(comparisons["ordering_flip"].eq(True).sum()),
        }
    )


CSV_TYPES = {"station_code": str, "station_a": str, "station_b": str, "variant_id": str}


def read_table(run: Path, name: str) -> pd.DataFrame:
    path = run / name
    if not path.exists():
        raise SourceError(f"缺少 {name}，請先執行 fe analyze")
    return pd.read_csv(path, dtype=CSV_TYPES)


def dumps(obj) -> str:
    return json.dumps(clean(obj), ensure_ascii=False, separators=(",", ":"), allow_nan=False)
