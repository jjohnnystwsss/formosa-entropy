"""報告驗收：首頁、彙總檔與 run 是否同一份，署名是否齊全，有沒有混入原始圖資。"""

from __future__ import annotations

import json
import re
from html.parser import HTMLParser
from pathlib import Path

import numpy as np

from .. import REPOSITORY
from ..errors import NumericCheckError, ReportError
from ..manifest import read_json
from ..pipeline import TABLES, load_manifest, read_table
from ..sources.pbf import sha256_file
from .figures import ATTRIBUTION, SYNTHETIC, image_credit

ALLOWED_SUFFIXES = {".html", ".css", ".js", ".json", ".csv", ".png"}
DATA_README = "data/README.txt"
LICENSE_LINK = "https://www.openstreetmap.org/copyright"
ODBL_LINK = "https://opendatacommons.org/licenses/odbl/1-0/"
STRONG_CLAIMS = ("穩健", "robust", "顯著較")


class _Links(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.links: list[str] = []
        self.resources: list[str] = []
        self.meta: dict[str, str] = {}

    def handle_starttag(self, tag, attrs) -> None:
        a = dict(attrs)
        if tag == "a" and a.get("href"):
            self.links.append(a["href"])
        if tag in ("script", "img", "iframe", "source") and a.get("src"):
            self.resources.append(a["src"])
        if tag == "link" and a.get("href"):
            self.resources.append(a["href"])
        if tag == "meta" and a.get("name"):
            self.meta[a["name"]] = a.get("content") or ""


def _parse(path: Path) -> _Links:
    parser = _Links()
    parser.feed(path.read_text(encoding="utf-8"))
    return parser


def check_tables(run: Path, manifest: dict) -> dict:
    """從匯出的 CSV 重新驗算守恆式，不信任記憶體裡的中間值。"""
    for name, expected in manifest["analysis"]["tables_sha256"].items():
        if sha256_file(run / name) != expected:
            raise ReportError(f"{name} 和 manifest 記錄的雜湊不同，請重跑 fe analyze")
    key = ["station_code", "side_m", "variant_id"]
    summary = read_table(run, "summary.csv")
    if summary.duplicated(key).any():
        raise NumericCheckError("summary.csv 主鍵重複")
    s = summary[summary["status"].ne("empty")].set_index(key)
    cells = read_table(run, "cells.csv").groupby(key)
    bins = read_table(run, "bins.csv")
    glob = bins[bins["scope"].eq("global")]
    errors = {
        "H − H_local − I": (s["h_nats"] - s["local_h_nats"] - s["mi_nats"]).abs().max(),
        "Σ 貢獻 − I": (cells["contribution"].sum().loc[s.index] - s["mi_nats"]).abs().max(),
        "Σ 格路長 − 總長": (cells["road_m"].sum().loc[s.index] / 1000.0 / s["length_km"] - 1.0)
        .abs()
        .max(),
        "由 bins 重算的 H": (
            glob.groupby(key)["share"]
            .apply(lambda p: -np.sum(p[p > 0] * np.log(p[p > 0])))
            .loc[s.index]
            - s["h_nats"]
        )
        .abs()
        .max(),
    }
    bad = {k: float(v) for k, v in errors.items() if not v <= 1e-9}
    if bad:
        raise NumericCheckError(f"匯出表驗算失敗：{bad}")
    return {k: f"{float(v):.1e}" for k, v in errors.items()}


def check_public(run: Path, public: Path, manifest: dict) -> dict:
    real = manifest["data_kind"] == "real"
    analysis = manifest["analysis"]
    files = [p for p in public.rglob("*") if p.is_file()]
    names = [p.relative_to(public).as_posix() for p in files]
    foreign = [n for n in names if Path(n).suffix not in ALLOWED_SUFFIXES and n != DATA_README]
    if foreign:
        raise ReportError(f"public/ 有不在白名單的檔案：{foreign}")
    for name in TABLES:
        if sha256_file(public / "data" / name) != analysis["tables_sha256"][name]:
            raise ReportError(f"下載檔 {name} 和這次分析不一致")
    text = (public / "assets" / "data.js").read_text(encoding="utf-8")
    data = json.loads(text.removeprefix("window.FE_DATA = ").rstrip().removesuffix(";"))
    expected = read_table(run, "summary.csv").astype(object)
    expected = expected.where(expected.notna(), None).to_dict("records")
    if data["summary"] != expected:
        raise ReportError("頁面內嵌的彙總值和 summary.csv 不一致")

    for page in sorted(public.glob("*.html")):
        doc = _parse(page)
        body = page.read_text(encoding="utf-8")
        if (doc.meta.get("fe-run-id"), doc.meta.get("fe-analysis-id")) != (
            manifest["run_id"],
            analysis["analysis_id"],
        ):
            raise ReportError(f"{page.name} 屬於另一個 run，請重跑 fe report")
        if remote := [r for r in doc.resources if re.match(r"(https?:)?//", r)]:
            raise ReportError(f"{page.name} 載入外部資源：{remote}")
        for ref in doc.links + doc.resources:
            if re.match(r"(https?:|mailto:|#)", ref):
                continue
            if not (public / ref.split("#")[0]).is_file():
                raise ReportError(f"{page.name} 的連結 {ref} 不存在")
        if real and (LICENSE_LINK not in doc.links or "© OpenStreetMap contributors" not in body):
            raise ReportError(f"{page.name} 缺少 OpenStreetMap 署名或授權連結")
        # ODbL 4.3 要說明資料採 ODbL；4.6 要提供衍生資料庫，或產生它的方法
        if real and not {ODBL_LINK, REPOSITORY} <= set(doc.links):
            raise ReportError(f"{page.name} 缺少 ODbL 連結，或沒有指出產生衍生資料的方法")
        if not real and "合成資料" not in body:
            raise ReportError(f"{page.name} 沒有標示合成資料")
        if not analysis["sensitivity_complete"]:
            found = [w for w in STRONG_CLAIMS if w in body.lower()]
            if found:
                raise ReportError(f"敏感度檢查未完成，{page.name} 不可使用：{found}")
    if DATA_README not in names:
        raise ReportError(f"下載表旁邊缺少授權說明 {DATA_README}")
    notice = (public / DATA_README).read_text(encoding="utf-8")
    if real and not all(x in notice for x in (LICENSE_LINK, ODBL_LINK, REPOSITORY)):
        raise ReportError(f"{DATA_README} 沒有寫明來源、ODbL 或產生方法")
    wanted = ATTRIBUTION if real else SYNTHETIC
    maps = sorted((public / "maps").glob("*.png"))
    if unsigned := [p.name for p in maps if image_credit(p) != wanted]:
        raise ReportError(f"地圖缺少署名：{unsigned}")
    count = len(data["stations"]) * len(data["sides"]) * 2
    if len(maps) != count:
        raise ReportError(f"地圖應有 {count} 張，實際 {len(maps)} 張")
    return {"files": len(files), "maps": len(maps)}


def check(run: Path) -> dict:
    manifest = load_manifest(run)
    if not manifest.get("analysis"):
        raise ReportError("還沒有分析結果，請先執行 fe analyze")
    quality = read_json(run / "quality.json")
    if quality["run_id"] != manifest["run_id"]:
        raise ReportError("quality.json 和 manifest.json 屬於不同 run")
    info = check_tables(run, manifest)
    public = run / "public"
    if not (public / "index.html").exists():
        raise ReportError("還沒有圖集，請先執行 fe report")
    return {"run_id": manifest["run_id"], **info, **check_public(run, public, manifest)}
