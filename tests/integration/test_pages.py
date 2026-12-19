"""以 GitHub Pages 的專案子路徑 ``/formosa-entropy/`` 實際逛過每個連結。"""

import shutil
import subprocess
import threading
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urljoin, urlsplit

import pytest

from formosa_entropy.errors import ReportError
from formosa_entropy.report.pages import package
from formosa_entropy.report.render import render

sync_api = pytest.importorskip("playwright.sync_api")
PREFIX = "/formosa-entropy/"
REAL_RUN = Path("build/tw01")


class PagesHandler(SimpleHTTPRequestHandler):
    """只回應子路徑底下的檔案，其餘一律 404，和專案網站相同。"""

    def do_GET(self):
        if not self.path.startswith(PREFIX):
            self.send_error(404)
            return
        self.path = "/" + self.path.removeprefix(PREFIX)
        super().do_GET()

    def log_message(self, *args):
        pass


@pytest.fixture
def serve():
    servers = []

    def start(folder):
        handler = partial(PagesHandler, directory=str(folder))
        httpd = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        servers.append(httpd)
        return f"http://127.0.0.1:{httpd.server_port}"

    yield start
    for httpd in servers:
        httpd.shutdown()
        httpd.server_close()


def crawl(origin):
    """從首頁開始走訪所有站內連結，回傳看過的網址與問題。"""
    seen, problems, queue = set(), [], [origin + PREFIX]
    with sync_api.sync_playwright() as p:
        try:
            browser = p.chromium.launch()
        except sync_api.Error as exc:
            pytest.skip(f"沒有可用的 Chromium：{exc.message.splitlines()[0]}")
        page = browser.new_page()
        page.on("pageerror", lambda e: problems.append(str(e)))
        page.on(
            "response",
            lambda r: problems.append(f"{r.status} {r.url}") if r.status >= 400 else None,
        )
        page.on(
            "request",
            lambda r: None if r.url.startswith(origin) else problems.append(f"連外 {r.url}"),
        )
        while queue:
            url = queue.pop()
            clean = urlsplit(url)._replace(fragment="").geturl()
            if clean in seen:
                continue
            seen.add(clean)
            if not clean.endswith((".html", "/")):
                reply = page.request.get(clean)
                if not reply.ok:
                    problems.append(f"{reply.status} {clean}")
                continue
            page.goto(clean)
            if page.locator("#results").count():
                page.wait_for_selector("#results[data-setting] .station")
            page.wait_for_function("[...document.images].every(i => i.complete && i.naturalWidth)")
            for href in page.locator("a[href]").evaluate_all(
                "xs => xs.map(x => x.getAttribute('href'))"
            ):
                target = urljoin(clean, href)
                if target.startswith(origin):
                    queue.append(target)
        # 英文頁的深連結要帶著設定進到互動圖集
        page.goto(origin + PREFIX + "en.html")
        page.locator("a[href*='layer=contrib']").click()
        page.wait_for_selector("#results[data-setting$='grid_half_shift'] .station")
        assert page.locator("input[name=layer][value='contrib']").is_checked()
        browser.close()
    return {u.removeprefix(origin + PREFIX) for u in seen}, problems


def test_demo_site_works_under_a_subpath(demo_run, tmp_path, serve):
    render(demo_run, demo_run / "public")
    out = tmp_path / "pages"
    info = package(demo_run, out)
    seen, problems = crawl(serve(out))
    assert problems == []
    assert {"", "index.html", "methods.html", "en.html", "data/summary.csv"} <= seen
    assert "data/README.txt" in seen

    def git(*args):
        return subprocess.run(
            ["git", "-C", str(out), *args], capture_output=True, text=True, check=True
        ).stdout.split()

    assert git("rev-list", "--count", "HEAD") == ["1"]
    assert git("remote") == []  # 沒有 remote，不可能順手推出去
    assert len(git("ls-files")) == info["files"]
    assert ".nojekyll" in git("ls-files")


def test_package_refuses_unchecked_or_foreign_targets(demo_run, tmp_path):
    render(demo_run, demo_run / "public")
    home = tmp_path / "something-else"
    home.mkdir()
    (home / "keep.txt").write_text("x")
    with pytest.raises(ReportError, match="不是 Pages 目錄"):
        package(demo_run, home)
    assert (home / "keep.txt").exists()
    shutil.copy(demo_run / "edges.parquet", demo_run / "public" / "data")
    with pytest.raises(ReportError, match="白名單"):
        package(demo_run, tmp_path / "pages")
    assert not (tmp_path / "pages").exists()


@pytest.mark.snapshot
@pytest.mark.skipif(not (REAL_RUN / "public").exists(), reason="沒有本機的真實圖集")
def test_real_site_works_under_a_subpath(tmp_path, serve):
    package(REAL_RUN, tmp_path / "pages")
    seen, problems = crawl(serve(tmp_path / "pages"))
    assert problems == []
    assert "en.html" in seen
