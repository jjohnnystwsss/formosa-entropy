"""把 ``public/`` 包成可以放上 GitHub Pages 的獨立 git 目錄。

圖集需要的全臺圖資會輪替，CI 沒辦法保證重建出同一份，所以發布的是本機驗收過的檔案。
輸出是一個和主程式庫無關的 git 目錄，只有一個 commit，沒有設定 remote：
主程式庫不會長出大檔案，也不會因為 ``git push --all`` 意外送出。
"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

from .. import REPOSITORY
from ..errors import ReportError
from ..manifest import replace_dir
from .check import check

BRANCH = "gh-pages"


def _git(folder: Path, *args: str) -> str:
    try:
        done = subprocess.run(
            ["git", "-C", str(folder), *args], capture_output=True, text=True, check=True
        )
    except (OSError, subprocess.CalledProcessError) as exc:
        detail = getattr(exc, "stderr", "") or exc
        raise ReportError(f"git {args[0]} 失敗：{detail}") from exc
    return done.stdout.strip()


def _author() -> dict[str, str]:
    """沿用主程式庫的 git 作者，避免混入全域的個人 email。沒有設定時用中性名稱。"""
    root = Path(__file__).resolve().parents[3]
    fallback = {"user.name": "formosa-entropy", "user.email": "formosa-entropy@localhost"}
    out = {}
    for key, default in fallback.items():
        try:
            out[key] = _git(root, "config", key) or default
        except ReportError:
            out[key] = default
    return out


def package(run: Path, out: Path) -> dict:
    info = check(run)
    if out.exists() and not (out / ".nojekyll").exists():
        raise ReportError(f"{out} 已存在而且不是 Pages 目錄，為免覆蓋請換一個位置")
    author = _author()
    with replace_dir(out) as tmp:
        shutil.copytree(run / "public", tmp, dirs_exist_ok=True)
        (tmp / ".nojekyll").touch()  # 不經 Jekyll 處理，檔案原樣送出
        _git(tmp, "init", "-q", "-b", BRANCH)
        for key, value in author.items():
            _git(tmp, "config", key, value)
        _git(tmp, "add", "--all")
        _git(tmp, "commit", "-q", "-m", f"Publish atlas {info['run_id']}")
    files = [p for p in out.rglob("*") if p.is_file() and ".git" not in p.relative_to(out).parts]
    return {
        "run_id": info["run_id"],
        "files": len(files),
        "size_mb": round(sum(p.stat().st_size for p in files) / 1e6, 1),
        "commit": _git(out, "rev-parse", "--short", "HEAD"),
        "publish_with": f"git -C {out} push --force {REPOSITORY}.git {BRANCH}",
    }
