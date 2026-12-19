"""讀取並驗證設定檔。站碼一律是字串。"""

from __future__ import annotations

import csv
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

import yaml

from .errors import ConfigError

CONFIG_DIR = Path(__file__).resolve().parents[2] / "configs"
# 站點是人工核校過的中心；座標落在框外幾乎必定是經緯度寫反。
TAIWAN_BOX = (118.0, 20.5, 123.0, 26.7)  # lon_min, lat_min, lon_max, lat_max


@dataclass(frozen=True)
class Station:
    code: str
    name_zh: str
    name_en: str
    lat: float
    lon: float


@dataclass(frozen=True)
class RoadFilter:
    include_highway: tuple[str, ...]
    exclude_tags: dict[str, tuple[str, ...]]


@dataclass(frozen=True)
class SensitivityConfig:
    bins: tuple[int, ...] = (24, 72)
    bearing_offset_deg: float = 5.0
    min_length_m: tuple[float, ...] = (0.0, 30.0)


@dataclass(frozen=True)
class StudyConfig:
    stations: tuple[str, ...]
    geographic_crs: str = "EPSG:4326"
    analysis_crs: str = "EPSG:3826"
    extract_margin_deg: float = 0.05
    check_margin_deg: float = 0.07
    window_side_m: tuple[int, ...] = (2000, 4000, 6000)
    primary_side_m: int = 4000
    grid_m: int = 1000
    bins: int = 36
    min_length_m: float = 10.0
    weight: str = "length"
    seed: int = 20261219
    permutations: int = 499
    sparse_n_eff: float = 20.0
    low_support_edges: int = 100
    small_gap_nats: float = 0.01
    margin_length_tolerance: float = 0.01
    margin_h_tolerance_nats: float = 0.01
    sensitivity: SensitivityConfig = field(default_factory=SensitivityConfig)

    def __post_init__(self) -> None:
        def need(ok: bool, msg: str) -> None:
            if not ok:
                raise ConfigError(f"study 設定無效：{msg}")

        need(len(self.stations) > 0, "stations 不可為空")
        need(all(isinstance(s, str) and s.isdigit() for s in self.stations), "站碼必須是數字字串")
        need(len(set(self.stations)) == len(self.stations), "站碼重複")
        need(self.geographic_crs == "EPSG:4326", "geographic_crs 只支援 EPSG:4326")
        need(self.analysis_crs == "EPSG:3826", "analysis_crs 只支援 EPSG:3826")
        need(self.primary_side_m in self.window_side_m, "primary_side_m 必須在 window_side_m 內")
        need(
            all(s > 0 and s % self.grid_m == 0 for s in self.window_side_m),
            "視窗邊長必須是 grid_m 的正整數倍",
        )
        need(self.grid_m > 0 and self.grid_m % 2 == 0, "grid_m 必須是正偶數")
        for b in (self.bins, *self.sensitivity.bins):
            need(b > 0 and b % 4 == 0, "分箱數必須是 4 的正倍數")
        need(self.weight == "length", "基準權重只支援 length")
        need(self.permutations >= 1, "permutations 至少為 1")
        need(self.min_length_m >= 0, "min_length_m 不可為負")
        need(
            0 < self.extract_margin_deg < self.check_margin_deg,
            "check_margin_deg 必須大於 extract_margin_deg",
        )

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


def _load_yaml(path: Path) -> dict[str, Any]:
    if not path.is_file():
        raise ConfigError(f"找不到設定檔 {path.name}")
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise ConfigError(f"{path.name} 不是合法的 YAML：{exc}") from exc
    if not isinstance(data, dict) or data.get("schema_version") != 1:
        raise ConfigError(f"{path.name} 的 schema_version 必須是 1")
    return data


def load_study(path: Path) -> StudyConfig:
    data = _load_yaml(path)
    data.pop("schema_version")
    sens = data.pop("sensitivity", {})
    known = set(StudyConfig.__dataclass_fields__) - {"sensitivity"}
    if unknown := set(data) - known:
        raise ConfigError(f"{path.name} 有不認得的欄位：{sorted(unknown)}")
    try:
        sensitivity = SensitivityConfig(
            bins=tuple(sens.get("bins", (24, 72))),
            bearing_offset_deg=float(sens.get("bearing_offset_deg", 5)),
            min_length_m=tuple(float(x) for x in sens.get("min_length_m", (0, 30))),
        )
        data["stations"] = tuple(data["stations"])
        data["window_side_m"] = tuple(int(x) for x in data["window_side_m"])
        data["min_length_m"] = float(data.get("min_length_m", 10))
        return StudyConfig(sensitivity=sensitivity, **data)
    except (KeyError, TypeError, ValueError) as exc:
        raise ConfigError(f"{path.name} 內容無效：{exc}") from exc


def load_roads(path: Path) -> RoadFilter:
    data = _load_yaml(path)
    include = tuple(data.get("include_highway") or ())
    exclude = {k: tuple(v) for k, v in (data.get("exclude_tags") or {}).items()}
    values = [x for v in exclude.values() for x in v]
    if not include or not all(isinstance(x, str) for x in (*include, *values)):
        raise ConfigError(f"{path.name} 的標籤值必須是字串（yes/no 要加引號）")
    return RoadFilter(include, exclude)


def load_stations(path: Path) -> dict[str, Station]:
    if not path.is_file():
        raise ConfigError(f"找不到站表 {path.name}")
    out: dict[str, Station] = {}
    with path.open(encoding="utf-8", newline="") as fh:
        for row in csv.DictReader(fh):
            try:
                st = Station(
                    code=row["station_code"].strip(),
                    name_zh=row["name_zh"].strip(),
                    name_en=row["name_en"].strip(),
                    lat=float(row["lat"]),
                    lon=float(row["lon"]),
                )
            except (KeyError, TypeError, ValueError, AttributeError) as exc:
                raise ConfigError(f"站表 {path.name} 有無效列：{row}") from exc
            if st.code in out:
                raise ConfigError(f"站表站碼重複：{st.code}")
            check_coordinates(st.code, st.lat, st.lon)
            out[st.code] = st
    return out


def check_coordinates(label: str, lat: float, lon: float) -> None:
    lon_min, lat_min, lon_max, lat_max = TAIWAN_BOX
    if lon_min <= lon <= lon_max and lat_min <= lat <= lat_max:
        return
    hint = "，經緯度看起來寫反了" if lon_min <= lat <= lon_max else ""
    raise ConfigError(f"站點 {label} 座標 lat={lat}, lon={lon} 不在臺灣範圍內{hint}")


def load_snapshot(path: Path, name: str) -> dict[str, Any]:
    snapshots = _load_yaml(path).get("snapshots", {})
    if name not in snapshots:
        raise ConfigError(f"未登記的快照 {name}；已登記：{sorted(snapshots)}")
    return snapshots[name]


def select_stations(study: StudyConfig, table: dict[str, Station]) -> list[Station]:
    missing = [c for c in study.stations if c not in table]
    if missing:
        raise ConfigError(f"站表缺少站碼：{missing}")
    return [table[c] for c in sorted(study.stations)]
