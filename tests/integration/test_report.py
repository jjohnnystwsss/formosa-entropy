"""報告內容與 fe check：同一個 run、署名、白名單、離線資源；以及 CLI 結束碼。"""

import json
import shutil
import sys

import pytest
from PIL import Image

from formosa_entropy import REPOSITORY, cli
from formosa_entropy.errors import NumericCheckError, ReportError, SourceError
from formosa_entropy.manifest import read_json, write_json
from formosa_entropy.pipeline import analyze
from formosa_entropy.report.check import check
from formosa_entropy.report.figures import ATTRIBUTION, SYNTHETIC, axis_bin, image_credit
from formosa_entropy.report.render import render


@pytest.fixture(scope="module")
def report_master(demo_run_master, tmp_path_factory):
    run = shutil.copytree(demo_run_master, tmp_path_factory.mktemp("report") / "run")
    render(run, run / "public")
    return run


@pytest.fixture
def report(report_master, tmp_path):
    return shutil.copytree(report_master, tmp_path / "run")


def test_report_passes_check(report_master):
    info = check(report_master)
    assert info["maps"] == 2 * 3 * 2
    suffixes = {p.suffix for p in (report_master / "public").rglob("*") if p.is_file()}
    assert suffixes == {".html", ".css", ".js", ".json", ".csv", ".png", ".txt"}
    html = (report_master / "public" / "index.html").read_text(encoding="utf-8")
    assert "合成資料" in html
    assert "穩健" not in html
    assert "地方閱讀筆記" not in html  # 沒有真實站區就不放地方筆記


def test_light_theme_only(report_master):
    css = (report_master / "public" / "assets" / "style.css").read_text(encoding="utf-8")
    assert "color-scheme: light" in css
    assert "prefers-color-scheme" not in css
    assert "data-theme" not in css


def test_maps_carry_credit(report_master):
    for path in (report_master / "public" / "maps").glob("*.png"):
        assert image_credit(path) == SYNTHETIC
        with Image.open(path) as im:
            assert im.size == (1200, 1310)


def test_real_report_requires_osm_attribution(report):
    """把同一份圖集標成真實資料：合成署名必須被擋下。"""
    manifest = read_json(report / "manifest.json")
    manifest["data_kind"] = "real"
    write_json(report / "manifest.json", manifest)
    with pytest.raises(ReportError, match="OpenStreetMap 署名"):
        check(report)
    render(report, report / "public")
    check(report)
    html = (report / "public" / "index.html").read_text(encoding="utf-8")
    assert "© OpenStreetMap contributors" in html
    for page in ("index.html", "methods.html", "en.html"):
        text = (report / "public" / page).read_text(encoding="utf-8")
        assert "opendatacommons.org/licenses/odbl" in text
        assert REPOSITORY in text  # ODbL 4.6：指出產生衍生資料的方法
    notice = report / "public" / "data" / "README.txt"
    assert "ODbL" in notice.read_text(encoding="utf-8")
    notice.write_text("no licence here", encoding="utf-8")
    with pytest.raises(ReportError, match="沒有寫明來源"):
        check(report)
    assert image_credit(next((report / "public" / "maps").glob("*.png"))) == ATTRIBUTION


def _drop_table_value(run):
    path = run / "public" / "data" / "summary.csv"
    path.write_text(path.read_text(encoding="utf-8").replace("ok", "OK", 1), encoding="utf-8")


def _leak_edges(run):
    shutil.copy(run / "edges.parquet", run / "public" / "data" / "edges.parquet")


def _remote_script(run):
    path = run / "public" / "index.html"
    text = path.read_text(encoding="utf-8")
    path.write_text(
        text.replace("</body>", '<script src="https://cdn.example/x.js"></script></body>'),
        encoding="utf-8",
    )


def _missing_notice(run):
    (run / "public" / "data" / "README.txt").write_text("")
    (run / "public" / "data" / "README.txt").rename(run / "public" / "data" / "note.txt")


def _broken_link(run):
    (run / "public" / "methods.html").unlink()


def _unsigned_map(run):
    path = next((run / "public" / "maps").glob("*.png"))
    with Image.open(path) as im:
        plain = im.convert("RGB")
    plain.save(path)


def _tampered_page_data(run):
    path = run / "public" / "assets" / "data.js"
    text = path.read_text(encoding="utf-8")
    data = json.loads(text.removeprefix("window.FE_DATA = ").rstrip().removesuffix(";"))
    data["summary"][0]["h_nats"] += 1e-9
    path.write_text(f"window.FE_DATA = {json.dumps(data)};", encoding="utf-8")


@pytest.mark.parametrize(
    ("damage", "message"),
    [
        (_drop_table_value, "不一致"),
        (_leak_edges, "白名單"),
        (_remote_script, "外部資源"),
        (_broken_link, "不存在"),
        (_missing_notice, "白名單"),
        (_unsigned_map, "缺少署名"),
        (_tampered_page_data, "不一致"),
    ],
)
def test_check_catches_damage(report, damage, message):
    damage(report)
    with pytest.raises(ReportError, match=message):
        check(report)


def test_stale_report_is_rejected_after_new_analysis(report):
    analyze(report, sensitivity=False)
    with pytest.raises(ReportError):
        check(report)


def test_numeric_damage_is_a_numeric_error(report):
    """雜湊一起被改掉時，仍由守恆式抓到。"""
    path = report / "cells.csv"
    lines = path.read_text(encoding="utf-8").splitlines()
    head = lines[0].split(",")
    row = next(i for i, x in enumerate(lines[1:], 1) if x.split(",")[head.index("n_edges")] != "0")
    parts = lines[row].split(",")
    parts[head.index("contribution")] = "0.5"
    lines[row] = ",".join(parts)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    from formosa_entropy.sources.pbf import sha256_file

    manifest = read_json(report / "manifest.json")
    manifest["analysis"]["tables_sha256"]["cells.csv"] = sha256_file(path)
    write_json(report / "manifest.json", manifest)
    with pytest.raises(NumericCheckError, match="貢獻"):
        check(report)


def test_unfinished_sensitivity_blocks_strong_claims(report):
    analyze(report, sensitivity=False)
    render(report, report / "public")
    check(report)
    page = report / "public" / "index.html"
    page.write_text(page.read_text(encoding="utf-8").replace("比較兩個站區", "結果穩健"), "utf-8")
    with pytest.raises(ReportError, match="不可使用"):
        check(report)


def test_render_needs_analysis(report):
    manifest = read_json(report / "manifest.json")
    manifest["analysis"] = None
    write_json(report / "manifest.json", manifest)
    with pytest.raises(SourceError, match="fe analyze"):
        render(report, report / "public")


def test_axis_colour_matches_rose_bins():
    assert axis_bin([0, 90, 180, 14, 104, 194, 284, 84.9, 85, 355]).tolist() == [
        0,
        0,
        0,
        1,
        1,
        1,
        1,
        8,
        0,
        0,
    ]


# --- 結束碼 -----------------------------------------------------------------------------


def run_cli(monkeypatch, *args):
    monkeypatch.setattr(sys, "argv", ["fe", *map(str, args)])
    with pytest.raises(SystemExit) as caught:
        cli.main()
    return caught.value.code


def test_exit_codes(monkeypatch, tmp_path, report, capsys):
    assert run_cli(monkeypatch, "analyze") == 2
    assert run_cli(monkeypatch, "build", "--snapshot", "nope", "--out", tmp_path / "x") == 2
    assert run_cli(monkeypatch, "analyze", "--run", tmp_path / "none") == 3
    missing = tmp_path / "missing.osm.pbf"
    assert run_cli(monkeypatch, "build", "--pbf", missing, "--out", tmp_path / "x") == 3
    _leak_edges(report)
    assert run_cli(monkeypatch, "check", "--run", report) == 5
    quality = read_json(report / "quality.json")
    quality["osmnx_reference"]["9001"]["4000"]["h_nats"] += 1
    write_json(report / "quality.json", quality)
    assert run_cli(monkeypatch, "analyze", "--run", report) == 4
    assert "結束碼 4" in capsys.readouterr().err


def test_demo_command_end_to_end(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(sys, "argv", ["fe", "demo", "--out", str(tmp_path / "demo")])
    cli.main()
    assert "合成示範完成" in capsys.readouterr().out
    assert (tmp_path / "demo" / "public" / "index.html").is_file()
    assert read_json(tmp_path / "demo" / "manifest.json")["data_kind"] == "synthetic"
