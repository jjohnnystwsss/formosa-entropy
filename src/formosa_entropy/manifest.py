"""run 的身分、JSON／CSV 寫檔與原子替換。"""

from __future__ import annotations

import hashlib
import json
import math
import platform
import resource
import shutil
import subprocess
import sys
import time
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from importlib.metadata import version
from pathlib import Path
from typing import Any

import numpy as np

from . import ALGORITHM_VERSION, __version__
from .errors import SourceError

PACKAGES = (
    "osmium",
    "osmnx",
    "networkx",
    "numpy",
    "geopandas",
    "shapely",
    "pyproj",
    "scipy",
    "pandas",
)


def canonical(obj: Any) -> str:
    return json.dumps(clean(obj), sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def digest(obj: Any, length: int = 12) -> str:
    return hashlib.sha256(canonical(obj).encode("utf-8")).hexdigest()[:length]


def clean(obj: Any) -> Any:
    """轉成標準 JSON：NumPy 型別還原，NaN 與無限值改為 null。"""
    if isinstance(obj, dict):
        return {str(k): clean(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [clean(v) for v in obj]
    if isinstance(obj, np.ndarray):
        return clean(obj.tolist())
    if isinstance(obj, (bool, np.bool_)):
        return bool(obj)
    if isinstance(obj, np.integer):
        return int(obj)
    if isinstance(obj, (float, np.floating)):
        return float(obj) if math.isfinite(obj) else None
    return obj


def write_json(path: Path, obj: Any) -> None:
    text = json.dumps(clean(obj), ensure_ascii=False, indent=2, allow_nan=False)
    path.write_text(text + "\n", encoding="utf-8")


def read_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise SourceError(f"{path.name} 無法讀取：{exc}") from exc


def now_utc() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def dependency_versions() -> dict[str, str]:
    return {"python": platform.python_version(), **{p: version(p) for p in PACKAGES}}


def code_version() -> dict[str, str | None]:
    root = Path(__file__).resolve().parents[2]
    commit = None
    if (root / ".git").exists():
        try:
            commit = subprocess.run(
                ["git", "-C", str(root), "describe", "--always", "--dirty"],
                capture_output=True,
                text=True,
                check=True,
                timeout=10,
            ).stdout.strip()
        except (OSError, subprocess.SubprocessError):
            commit = None
    return {"package": __version__, "algorithm": ALGORITHM_VERSION, "git": commit}


@contextmanager
def replace_dir(target: Path) -> Iterator[Path]:
    """在旁邊的暫存夾寫完才換上。中途失敗時，上次的有效結果原封不動。"""
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(f".{target.name}.tmp")
    old = target.with_name(f".{target.name}.old")
    for stale in (tmp, old):
        shutil.rmtree(stale, ignore_errors=True)
    tmp.mkdir()
    try:
        yield tmp
        if target.exists():
            target.replace(old)
        tmp.replace(target)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
        if target.exists():
            shutil.rmtree(old, ignore_errors=True)
        elif old.exists():
            old.replace(target)


class StageTimer:
    """記錄單一指令的牆鐘、CPU 與尖峰記憶體。尖峰值是整個行程到目前為止的最高點。"""

    def __init__(self) -> None:
        self._wall, self._cpu = time.monotonic(), time.process_time()

    def stop(self) -> dict[str, float]:
        peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        unit = 1 if sys.platform == "darwin" else 1024
        return {
            "wall_s": round(time.monotonic() - self._wall, 2),
            "cpu_s": round(time.process_time() - self._cpu, 2),
            "peak_rss_mb": round(peak * unit / 1e6, 1),
        }


def record_runtime(run: Path, stage: str, usage: dict[str, float]) -> None:
    path = run / "runtime.json"
    data = read_json(path) if path.exists() else {}
    data[stage] = usage
    write_json(path, data)


def dir_bytes(path: Path) -> int:
    return sum(p.stat().st_size for p in path.rglob("*") if p.is_file())
