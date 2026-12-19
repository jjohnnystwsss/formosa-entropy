"""核對臺鐵官方站表與本專案固定的站點座標（規格 2.1）。

只產生變動清單，不會改寫 ``stations-v1.csv``；需要更動時由人工核校後另建 v2。
"""

from __future__ import annotations

import json
from collections import defaultdict
from pathlib import Path

from pyproj import Geod

from ..config import Station, check_coordinates
from ..errors import ConfigError, SourceError

MAX_SHIFT_M = 50.0
_GEOD = Geod(ellps="WGS84")


def parse_gps(text: str) -> tuple[float, float]:
    """官方 gps 欄是「緯度 空白 經度」，回傳 (lat, lon)。"""
    parts = str(text or "").split()
    if len(parts) != 2:
        raise ValueError(f"gps 格式不符：{text!r}")
    return float(parts[0]), float(parts[1])


def load_official(path: Path) -> list[dict]:
    try:
        rows = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise SourceError(f"臺鐵站表無法讀取：{exc}") from exc
    if not isinstance(rows, list) or not rows:
        raise SourceError("臺鐵站表不是非空陣列")
    return rows


def diff_stations(rows: list[dict], stations: list[Station]) -> list[dict]:
    """逐站列出需要人工處理的差異。空清單代表完全可用。"""
    by_code: dict[str, list[dict]] = defaultdict(list)
    for row in rows:
        by_code[str(row.get("stationCode", "")).strip()].append(row)
    issues: list[dict] = []

    def add(st: Station, kind: str, detail: str, **extra) -> None:
        issues.append({"station_code": st.code, "kind": kind, "detail": detail, **extra})

    for st in stations:
        found = by_code.get(st.code, [])
        if len(found) != 1:
            add(st, "code_not_unique", f"官方站表有 {len(found)} 筆站碼 {st.code}")
            continue
        row = found[0]
        name = str(row.get("stationName", "")).strip()
        if name != st.name_zh:
            add(st, "name_mismatch", f"官方站名 {name!r}，本表 {st.name_zh!r}")
        try:
            lat, lon = parse_gps(row.get("gps"))
            check_coordinates(st.code, lat, lon)
        except (ValueError, ConfigError) as exc:
            add(st, "bad_coordinates", str(exc))
            continue
        shift = abs(_GEOD.inv(st.lon, st.lat, lon, lat)[2])
        if shift > MAX_SHIFT_M:
            add(st, "moved", f"位移 {shift:.1f} m，超過 {MAX_SHIFT_M:.0f} m", shift_m=shift)
    return issues


def verify_official(path: Path, stations: list[Station]) -> None:
    issues = diff_stations(load_official(path), stations)
    if issues:
        lines = "；".join(f"{i['station_code']} {i['detail']}" for i in issues)
        raise SourceError(f"臺鐵站表與固定站點不符，需人工核校後另建新版：{lines}")
