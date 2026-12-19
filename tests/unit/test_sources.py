"""F09 與來源層：站表核對、雜湊、續傳、截斷。"""

import hashlib
import json
import re
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from formosa_entropy.config import (
    CONFIG_DIR,
    Station,
    load_roads,
    load_snapshot,
    load_stations,
    load_study,
    select_stations,
)
from formosa_entropy.errors import ConfigError, SourceError
from formosa_entropy.sources import pbf
from formosa_entropy.sources.stations import diff_stations, load_official, verify_official

HSINCHU = Station("1210", "新竹", "Hsinchu", 24.80157, 120.97157)


def official(**change):
    row = {"stationCode": "1210", "stationName": "新竹", "gps": "24.80157 120.97157"}
    return [row | change]


# --- 站表 -------------------------------------------------------------------------------


def test_official_match_gives_no_issue():
    assert diff_stations(official(), [HSINCHU]) == []


@pytest.mark.parametrize(
    ("rows", "kind"),
    [
        (official(gps="120.97157 24.80157"), "bad_coordinates"),
        (official(gps=""), "bad_coordinates"),
        (official(stationName="北新竹"), "name_mismatch"),
        (official(gps="24.80257 120.97157"), "moved"),
        (official() + official(), "code_not_unique"),
        ([], "code_not_unique"),
    ],
)
def test_f09_official_problems_are_listed(rows, kind):
    assert [i["kind"] for i in diff_stations(rows, [HSINCHU])] == [kind]


def test_f09_swapped_coordinates_stop_the_run(tmp_path):
    path = tmp_path / "s.json"
    path.write_text(json.dumps(official(gps="120.97157 24.80157")), encoding="utf-8")
    with pytest.raises(SourceError, match="寫反"):
        verify_official(path, [HSINCHU])
    path.write_text("[{", encoding="utf-8")
    with pytest.raises(SourceError, match="無法讀取"):
        load_official(path)


def test_small_shift_is_tolerated():
    assert diff_stations(official(gps="24.80187 120.97157"), [HSINCHU]) == []  # 約 33 m


# --- 設定 -------------------------------------------------------------------------------


def test_shipped_config_is_consistent():
    study = load_study(CONFIG_DIR / "study-v1.yaml")
    stations = select_stations(study, load_stations(CONFIG_DIR / "stations-v1.csv"))
    assert [s.code for s in stations] == ["1000", "1210", "3300", "4080", "4220", "4400"]
    assert load_roads(CONFIG_DIR / "roads-v1.yaml").exclude_tags["access"] == ("private", "no")
    snap = load_snapshot(CONFIG_DIR / "snapshots-v1.yaml", "tw01")
    assert re.fullmatch(r"[0-9a-f]{64}", snap["pbf"]["sha256"])


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ("bins: 36", "bins: 30"),
        ("primary_side_m: 4000", "primary_side_m: 5000"),
        ('["1000", "1210"', '[1000, "1210"'),
        ("grid_m: 1000", "grid_m: 1500"),
        ("seed: 20261219", "sead: 20261219"),
        ("schema_version: 1", "schema_version: 9"),
    ],
)
def test_bad_study_is_rejected(tmp_path, old, new):
    text = (CONFIG_DIR / "study-v1.yaml").read_text(encoding="utf-8")
    assert old in text
    path = tmp_path / "study.yaml"
    path.write_text(text.replace(old, new), encoding="utf-8")
    with pytest.raises(ConfigError):
        load_study(path)


def test_swapped_station_table_is_rejected(tmp_path):
    path = tmp_path / "stations.csv"
    path.write_text(
        "station_code,name_zh,name_en,lat,lon\n1210,新竹,Hsinchu,120.97157,24.80157\n",
        encoding="utf-8",
    )
    with pytest.raises(ConfigError, match="寫反"):
        load_stations(path)


# --- 下載 -------------------------------------------------------------------------------

BODY = bytes(range(256)) * 40
SHA = hashlib.sha256(BODY).hexdigest()


@pytest.fixture
def server():
    """支援 Range／If-Range 的最小伺服器，state 可改變行為。"""
    state = {"etag": '"v1"', "truncate": None, "requests": []}

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            state["requests"].append(dict(self.headers))
            start, status = 0, 200
            rng = self.headers.get("Range")
            if rng and self.headers.get("If-Range") == state["etag"]:
                start, status = int(re.match(r"bytes=(\d+)-", rng)[1]), 206
            self.send_response(status)
            payload = BODY[start:]
            self.send_header("Content-Length", str(len(payload)))
            self.send_header("ETag", state["etag"])
            if status == 206:
                end = len(BODY) - 1
                self.send_header("Content-Range", f"bytes {start}-{end}/{len(BODY)}")
            self.end_headers()
            self.wfile.write(payload[: state["truncate"]])

        def log_message(self, *args):
            pass

    httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    state["url"] = f"http://127.0.0.1:{httpd.server_port}/x.pbf"
    yield state
    httpd.shutdown()
    httpd.server_close()


def test_download_then_resume_same_version(server, tmp_path):
    dest = tmp_path / "x.pbf"
    server["truncate"] = 3000
    with pytest.raises(SourceError, match=r"續傳|中斷"):
        pbf.download(server["url"], dest, SHA)
    assert not dest.exists()
    part = tmp_path / "x.pbf.part"
    part.write_bytes(BODY[:3000])
    server["truncate"] = None
    meta = pbf.download(server["url"], dest, SHA)
    assert meta["resumed"] is True
    assert dest.read_bytes() == BODY
    assert not part.exists()
    agent = server["requests"][-1]["User-Agent"]
    assert "@" not in agent


def test_resume_restarts_when_server_version_changed(server, tmp_path):
    dest = tmp_path / "x.pbf"
    (tmp_path / "x.pbf.part").write_bytes(b"old version bytes")
    (tmp_path / "x.pbf.part.etag").write_text('"v0"', encoding="utf-8")
    meta = pbf.download(server["url"], dest, SHA)
    assert meta["resumed"] is False
    assert dest.read_bytes() == BODY


def test_checksum_mismatch_is_quarantined(server, tmp_path):
    dest = tmp_path / "x.pbf"
    with pytest.raises(SourceError, match="隔離"):
        pbf.download(server["url"], dest, "0" * 64)
    assert not dest.exists()
    assert [p.name for p in tmp_path.iterdir()] == [f"x.pbf.rejected-{SHA[:12]}"]


def test_inspect_rejects_missing_wrong_and_garbage(tmp_path):
    with pytest.raises(SourceError, match="找不到"):
        pbf.inspect(tmp_path / "none.osm.pbf")
    bad = tmp_path / "bad.osm.pbf"
    bad.write_bytes(b"\x00\x01\x02 not a pbf")
    with pytest.raises(SourceError, match="不符"):
        pbf.inspect(bad, "0" * 64)
    with pytest.raises(SourceError, match="損毀"):
        pbf.inspect(bad)
