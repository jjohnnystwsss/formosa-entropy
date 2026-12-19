import shutil
from pathlib import Path

import pytest

from formosa_entropy.config import CONFIG_DIR, Station, StudyConfig, load_roads
from formosa_entropy.pipeline import Inputs, analyze, build
from formosa_entropy.sources import pbf
from formosa_entropy.synthetic import DEMO_STATIONS, write_demo_network

ROADS = load_roads(CONFIG_DIR / "roads-v1.yaml")


def demo_inputs(source: Path, cache: Path, **study) -> Inputs:
    stations = [Station(c, n, e, lat, lon) for c, n, e, lat, lon in DEMO_STATIONS]
    settings = {"permutations": 25, **study}
    return Inputs(
        source=pbf.inspect(source),
        stations=stations,
        study=StudyConfig(stations=tuple(s.code for s in stations), **settings),
        roads=ROADS,
        snapshot="demo",
        data_kind="synthetic",
        source_meta={"license": "自造資料", "attribution": "合成資料"},
        cache_root=cache,
    )


@pytest.fixture(scope="session")
def demo_xml(tmp_path_factory):
    return write_demo_network(tmp_path_factory.mktemp("demo-src") / "demo.osm")


@pytest.fixture(scope="session")
def demo_run_master(demo_xml, tmp_path_factory):
    root = tmp_path_factory.mktemp("demo-run")
    run = root / "run"
    build(demo_inputs(demo_xml, root / "cache"), run)
    analyze(run, sensitivity=True)
    return run


@pytest.fixture
def demo_run(demo_run_master, tmp_path):
    """可自由破壞的副本。"""
    return Path(shutil.copytree(demo_run_master, tmp_path / "run"))
