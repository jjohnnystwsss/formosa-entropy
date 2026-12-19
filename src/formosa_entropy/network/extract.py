"""從 PBF（或 OSM XML）串流抽出候選道路，寫成含完整節點的 OSM XML（規格 3.1）。"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

import osmium
from osmium.filter import EntityFilter, KeyFilter

from ..config import RoadFilter, Station
from ..errors import SourceError


@dataclass
class StationCounts:
    """站點取料矩形內，至少一個節點在框內的 highway way 的去向。"""

    selected: Counter = field(default_factory=Counter)  # 依 highway 類型
    not_included: Counter = field(default_factory=Counter)  # 白名單外的 highway 類型
    excluded: Counter = field(default_factory=Counter)  # 依過濾原因
    unresolved_ways: list[int] = field(default_factory=list)

    def as_dict(self) -> dict:
        return {
            "ways_selected": sum(self.selected.values()),
            "ways_selected_by_highway": dict(sorted(self.selected.items())),
            "ways_not_included_by_highway": dict(sorted(self.not_included.items())),
            "ways_excluded_by_reason": dict(sorted(self.excluded.items())),
            "ways_with_unresolved_nodes": self.unresolved_ways,
        }


@dataclass(frozen=True)
class Extract:
    margin_deg: float
    xml: Path
    n_ways: int
    counts: dict[str, StationCounts]


def classify(tags, n_nodes: int, roads: RoadFilter) -> str | None:
    """回傳排除原因，None 代表納入。"""
    if tags.get("highway") not in roads.include_highway:
        return "highway_not_included"
    for key, banned in roads.exclude_tags.items():
        if (value := tags.get(key)) in banned:
            return f"{key}={value}"
    return "fewer_than_two_nodes" if n_nodes < 2 else None


def extract(
    source: Path,
    stations: list[Station],
    roads: RoadFilter,
    margins_deg: list[float],
    out_dir: Path,
    index: str = "flex_mem",
) -> list[Extract]:
    """單次串流，同時為每個取料範圍各寫一份聯集 XML。重疊站區的 way 只寫一次。"""
    margins = sorted(margins_deg)
    widest = margins[-1]
    out_dir.mkdir(parents=True, exist_ok=True)
    counts = {m: {s.code: StationCounts() for s in stations} for m in margins}
    n_ways = dict.fromkeys(margins, 0)
    paths = {m: out_dir / f"roads-{round(m * 1000):03d}.osm" for m in margins}
    writers = {
        m: osmium.BackReferenceWriter(str(p), ref_src=str(source), overwrite=True)
        for m, p in paths.items()
    }
    fp = (
        osmium.FileProcessor(str(source), osmium.osm.NODE | osmium.osm.WAY)
        .with_locations(index)
        .with_filter(EntityFilter(osmium.osm.WAY))
        .with_filter(KeyFilter("highway"))
    )
    try:
        for way in fp:
            points = [(n.location.lon, n.location.lat) for n in way.nodes if n.location.valid()]
            if not points:
                continue
            # 先用最寬的框淘汰，絕大多數 way 在這裡就離開
            near = [
                s
                for s in stations
                if any(abs(x - s.lon) <= widest and abs(y - s.lat) <= widest for x, y in points)
            ]
            if not near:
                continue
            reason = classify(way.tags, len(way.nodes), roads)
            unresolved = len(points) < len(way.nodes)
            for m in margins:
                hit = False
                for s in near:
                    if not any(abs(x - s.lon) <= m and abs(y - s.lat) <= m for x, y in points):
                        continue
                    c = counts[m][s.code]
                    if reason is None:
                        hit = True
                        c.selected[way.tags["highway"]] += 1
                        if unresolved:
                            c.unresolved_ways.append(way.id)
                    elif reason == "highway_not_included":
                        c.not_included[way.tags["highway"]] += 1
                    else:
                        c.excluded[reason] += 1
                if hit:
                    writers[m].add_way(way)
                    n_ways[m] += 1
        broken = {
            code: c.unresolved_ways
            for m in margins
            for code, c in counts[m].items()
            if c.unresolved_ways
        }
        if broken:
            raise SourceError(f"入選道路有缺漏節點，停止建圖（站碼: way）：{broken}")
        for w in writers.values():
            w.close()
    except RuntimeError as exc:
        if isinstance(exc, SourceError):
            raise
        raise SourceError(f"{source.name} 讀取中斷，檔案可能截斷：{exc}") from exc
    empty = [c for c, v in counts[margins[0]].items() if not v.selected]
    if len(empty) == len(stations):
        raise SourceError("所有站區都沒有任何候選道路，來源與站表可能不相符")
    return [Extract(m, paths[m], n_ways[m], counts[m]) for m in margins]
