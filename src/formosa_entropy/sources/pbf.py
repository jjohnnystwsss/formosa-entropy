"""OSM PBF 的取得、雜湊核對與截斷檢查（規格 2.2）。"""

from __future__ import annotations

import hashlib
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import osmium
import requests

from ..errors import SourceError

USER_AGENT = "formosa-entropy/0.1 (reproducible research script)"
CHUNK = 1 << 20
READ_TIMEOUT_S = 90
TOTAL_TIMEOUT_S = 30 * 60


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        while chunk := fh.read(CHUNK):
            digest.update(chunk)
    return digest.hexdigest()


@dataclass(frozen=True)
class SourceFile:
    path: Path
    bytes: int
    sha256: str
    header_timestamp: str | None
    fully_verified: bool  # True 表示雜湊與登記值相符


def read_header(path: Path) -> dict[str, str | None]:
    try:
        reader = osmium.io.Reader(str(path), osmium.osm.NOTHING)
        try:
            header = reader.header()
            keys = ("osmosis_replication_timestamp", "generator")
            return {k: header.get(k) or None for k in keys}
        finally:
            reader.close()
    except RuntimeError as exc:
        raise SourceError(f"{path.name} 標頭無法讀取，檔案可能損毀：{exc}") from exc


def inspect(path: Path, expected_sha256: str | None = None) -> SourceFile:
    """核對檔案。登記過的快照以雜湊為準；未登記的檔案靠串流讀完整份來發現截斷。"""
    if not path.is_file():
        raise SourceError(f"找不到 {path.name}。可執行 fe fetch，或自行下載後以 --pbf 指定路徑。")
    digest = sha256_file(path)
    if expected_sha256 and digest != expected_sha256:
        raise SourceError(
            f"{path.name} 的 SHA-256 為 {digest[:12]}…，與登記值 {expected_sha256[:12]}… 不符。"
            "檔案可能截斷，或官方已換版；換版請另立新快照名稱。"
        )
    header = read_header(path)
    return SourceFile(
        path=path,
        bytes=path.stat().st_size,
        sha256=digest,
        header_timestamp=header["osmosis_replication_timestamp"],
        fully_verified=expected_sha256 is not None,
    )


def download(
    url: str,
    dest: Path,
    expected_sha256: str | None = None,
    session: requests.Session | None = None,
    total_timeout_s: float = TOTAL_TIMEOUT_S,
) -> dict:
    """串流下載到 .part，核對後才換成正式檔名。

    續傳以 If-Range 綁定 ETag：伺服器回 206 才接續，回 200 就從頭寫，避免拼接兩個版本。
    """
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_name(dest.name + ".part")
    etag_file = dest.with_name(dest.name + ".part.etag")
    http = session or requests.Session()
    headers = {"User-Agent": USER_AGENT, "Accept-Encoding": "identity"}
    offset = part.stat().st_size if part.exists() and etag_file.exists() else 0
    if offset:
        headers["Range"] = f"bytes={offset}-"
        headers["If-Range"] = etag_file.read_text(encoding="utf-8").strip()
    deadline = time.monotonic() + total_timeout_s
    try:
        with http.get(url, headers=headers, stream=True, timeout=(30, READ_TIMEOUT_S)) as resp:
            if resp.status_code not in (200, 206):
                raise SourceError(f"下載失敗：HTTP {resp.status_code}")
            content_range = resp.headers.get("Content-Range", "")
            resumed = resp.status_code == 206 and content_range.startswith(f"bytes {offset}-")
            if resp.status_code == 206 and not resumed:
                raise SourceError(f"續傳範圍不符：{content_range!r}")
            etag = resp.headers.get("ETag", "")
            if etag and not etag.startswith("W/"):
                etag_file.write_text(etag, encoding="utf-8")
            else:
                etag_file.unlink(missing_ok=True)
            declared = resp.headers.get("Content-Length")
            expected_size = int(declared) + (offset if resumed else 0) if declared else None
            with part.open("ab" if resumed else "wb") as fh:
                for chunk in resp.iter_content(CHUNK):
                    fh.write(chunk)
                    if time.monotonic() > deadline:
                        raise SourceError("下載超過總時限，已保留 .part 供續傳")
            meta = {
                "url": url,
                "etag": etag or None,
                "last_modified": resp.headers.get("Last-Modified"),
                "content_length": expected_size,
                "resumed": resumed,
                "retrieved_at": datetime.now(UTC).isoformat(timespec="seconds"),
            }
    except requests.RequestException as exc:
        raise SourceError(f"下載中斷，已保留 .part 供續傳：{exc}") from exc

    size = part.stat().st_size
    if expected_size is not None and size != expected_size:
        raise SourceError(f"下載不完整：{size} / {expected_size} bytes，已保留 .part 供續傳")
    digest = sha256_file(part)
    etag_file.unlink(missing_ok=True)
    if expected_sha256 and digest != expected_sha256:
        quarantine = dest.with_name(f"{dest.name}.rejected-{digest[:12]}")
        part.replace(quarantine)
        raise SourceError(
            f"下載檔的 SHA-256 {digest[:12]}… 與登記值不符，已隔離為 {quarantine.name}"
        )
    part.replace(dest)
    return {**meta, "bytes": size, "sha256": digest}
