"""兩份 README 的數字必須一致；本機有真實快照時，也要和彙總表一致。"""

import re
from pathlib import Path

import pytest

from formosa_entropy.pipeline import read_table

ROOT = Path(__file__).parents[2]
RUN = Path("build/tw01")
CODES = ("1000", "1210", "3300", "4080", "4220", "4400")


def result_table(name):
    text = (ROOT / name).read_text(encoding="utf-8")
    rows = re.findall(r"^\| [^|]+ \| ([\d,]+) \| ((?:[\d.]+ \| ?){5})$", text, re.M)
    return [[n.replace(",", ""), *re.findall(r"[\d.]+", rest)] for n, rest in rows]


def test_both_readmes_agree():
    english, chinese = result_table("README.md"), result_table("README.zh-TW.md")
    assert len(english) == 6
    assert english == chinese
    for phrase in ("0.009", "0.634", "0.483", "3.068", "165"):
        for name in ("README.md", "README.zh-TW.md"):
            assert phrase in (ROOT / name).read_text(encoding="utf-8"), (name, phrase)


def test_readme_links_resolve():
    for name in ("README.md", "README.zh-TW.md", "DATA_SOURCES.md"):
        text = (ROOT / name).read_text(encoding="utf-8")
        for target in re.findall(r"\]\((?!https?:|#)([^)#]+)", text):
            assert (ROOT / target).is_file(), (name, target)


@pytest.mark.snapshot
@pytest.mark.skipif(not (RUN / "summary.csv").exists(), reason="沒有本機的真實快照")
def test_readme_matches_the_summary():
    s = read_table(RUN, "summary.csv").set_index(["variant_id", "side_m", "station_code"])
    columns = ["h_nats", "local_h_nats", "mi_nats", "null_mean", "excess_nats"]
    for code, shown in zip(CODES, result_table("README.md"), strict=True):
        row = s.loc[("primary", 4000, code)]
        assert shown == [str(row["n_edges"]), *(f"{row[c]:.3f}" for c in columns)]
    assert f"{s.loc[('curve_segments', 4000, '1210'), 'mi_nats']:.3f}" == "0.483"
    assert f"{s.loc[('curve_segments', 4000, '4220'), 'mi_nats']:.3f}" == "0.503"
    assert f"{s.loc[('extract_margin_070', 4000, '1000'), 'h_nats']:.3f}" == "3.068"
    flips = read_table(RUN, "comparisons.csv")
    flips = flips[flips["ordering_flip"].eq(True)].groupby("metric").size()
    assert (flips["h"], flips["mi"]) == (14, 19)
