"""命令列。結束碼：0 成功、2 參數無效、3 來源不完整、4 數值驗算失敗、5 報告未通過。"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Annotated

import typer

from .config import (
    CONFIG_DIR,
    Station,
    StudyConfig,
    load_roads,
    load_snapshot,
    load_stations,
    load_study,
    select_stations,
)
from .errors import ConfigError, FormosaError, SourceError
from .manifest import StageTimer, now_utc, read_json, record_runtime, write_json
from .pipeline import Inputs, analyze, build
from .sources import pbf
from .sources.stations import verify_official

app = typer.Typer(add_completion=False, no_args_is_help=True, pretty_exceptions_enable=False)
DATA = Path("data")


def _snapshot_dir(name: str) -> Path:
    return DATA / "raw" / name


def _say(title: str, info: dict) -> None:
    typer.echo(title)
    for k, v in info.items():
        typer.echo(f"  {k}: {v}")


@app.command()
def fetch(
    snapshot: Annotated[str, typer.Option(help="configs/snapshots-v1.yaml 登記的名稱")] = "tw01",
) -> None:
    """取得並核對來源。本機檔案的雜湊已相符時，不會重新下載。"""
    meta = load_snapshot(CONFIG_DIR / "snapshots-v1.yaml", snapshot)
    home = _snapshot_dir(snapshot)
    record_path = home / "snapshot.json"
    record = read_json(record_path) if record_path.exists() else {"snapshot": snapshot}
    for kind in ("stations", "pbf"):
        spec = meta[kind]
        dest = home / spec["filename"]
        if dest.exists() and pbf.sha256_file(dest) == spec["sha256"]:
            typer.echo(f"{spec['filename']}：本機檔案雜湊相符，不下載")
            record.setdefault(kind, {"retrieved_at": None, "note": "檔案由使用者提供"})
        elif dest.exists():
            raise SourceError(f"{dest} 的雜湊與登記值不符。請先移走該檔，再重新執行")
        else:
            typer.echo(f"下載 {spec['url']}")
            record[kind] = pbf.download(spec["url"], dest, spec["sha256"])
        record[kind] |= {"sha256": spec["sha256"], "verified_at": now_utc()}
    study = load_study(CONFIG_DIR / "study-v1.yaml")
    stations = select_stations(study, load_stations(CONFIG_DIR / "stations-v1.csv"))
    verify_official(home / meta["stations"]["filename"], stations)
    header = pbf.read_header(home / meta["pbf"]["filename"])
    if header["osmosis_replication_timestamp"] != meta["pbf"]["replication_timestamp"]:
        raise SourceError("PBF 標頭時間與登記值不符")
    write_json(record_path, record)
    typer.echo(
        f"{snapshot} 核對完成：PBF 標頭 {meta['pbf']['replication_timestamp']}，6 站座標相符"
    )


@app.command("build")
def build_command(
    out: Annotated[Path, typer.Option(help="輸出資料夾")],
    snapshot: Annotated[str, typer.Option()] = "tw01",
    config: Annotated[Path, typer.Option()] = CONFIG_DIR / "study-v1.yaml",
    pbf_file: Annotated[Path | None, typer.Option("--pbf", help="自備的 PBF")] = None,
    offline: Annotated[bool, typer.Option(help="不做任何網路請求")] = False,
) -> None:
    """抽取道路、建圖並產生路段表。"""
    timer = StageTimer()
    study = load_study(config)
    stations = select_stations(study, load_stations(CONFIG_DIR / "stations-v1.csv"))
    meta = load_snapshot(CONFIG_DIR / "snapshots-v1.yaml", snapshot)
    home = _snapshot_dir(snapshot)
    if pbf_file is not None:
        source = pbf.inspect(pbf_file)
        registered = source.sha256 == meta["pbf"]["sha256"]
        name = snapshot if registered else f"custom-{source.sha256[:8]}"
        source_meta = {**meta["pbf"], "snapshot_registered": registered}
        if not registered:
            source_meta |= {"url": None, "replication_timestamp": source.header_timestamp}
        source = pbf.SourceFile(
            source.path, source.bytes, source.sha256, source.header_timestamp, registered
        )
    else:
        path = home / meta["pbf"]["filename"]
        if not path.exists() and not offline:
            raise SourceError(f"本機沒有快照 {snapshot}。請先執行 fe fetch --snapshot {snapshot}")
        source = pbf.inspect(path, meta["pbf"]["sha256"])
        name, source_meta = snapshot, dict(meta["pbf"])
    official = home / meta["stations"]["filename"]
    station_check = "official JSON not available"
    if official.exists():
        verify_official(official, stations)
        station_check = f"official JSON sha256 {pbf.sha256_file(official)}"
    record = home / "snapshot.json"
    source_meta["retrieved"] = read_json(record) if record.exists() else None
    source_meta["stations_source"] = {**meta["stations"], "check": station_check}
    info = build(
        Inputs(
            source=source,
            stations=stations,
            study=study,
            roads=load_roads(CONFIG_DIR / "roads-v1.yaml"),
            snapshot=name,
            data_kind="real",
            source_meta=source_meta,
            cache_root=DATA / "cache",
        ),
        out,
    )
    record_runtime(out, "build", timer.stop())
    _say("建置完成", info)


@app.command("analyze")
def analyze_command(
    run: Annotated[Path, typer.Option()],
    sensitivity: Annotated[bool, typer.Option(help="加跑第 7 節全部變體")] = False,
    stations: Annotated[str | None, typer.Option(help="逗號分隔的站碼，只跑部分站")] = None,
    offline: Annotated[bool, typer.Option(help="本階段本來就不連網")] = False,
) -> None:
    """分解、重排與敏感度。"""
    timer = StageTimer()
    only = [s.strip() for s in stations.split(",") if s.strip()] if stations else None
    info = analyze(run, sensitivity, only)
    record_runtime(run, "analyze", timer.stop())
    _say("分析完成" + ("（partial，只含部分站）" if info["partial"] else ""), info)


@app.command("report")
def report_command(
    run: Annotated[Path, typer.Option()],
    out: Annotated[Path, typer.Option()],
    offline: Annotated[bool, typer.Option(help="本階段本來就不連網")] = False,
) -> None:
    """產生靜態圖集。"""
    from .report.render import render

    timer = StageTimer()
    info = render(run, out)
    record_runtime(run, "report", timer.stop())
    _say("圖集完成", info)


@app.command("check")
def check_command(run: Annotated[Path, typer.Option()]) -> None:
    """核對資料、驗算與首頁是否屬於同一個 run。"""
    from .report.check import check

    _say("檢查通過", check(run))


@app.command("pages")
def pages_command(
    run: Annotated[Path, typer.Option()],
    out: Annotated[Path, typer.Option()] = Path("build/pages"),
) -> None:
    """把通過檢查的圖集包成 GitHub Pages 分支。只在本機產生，不會推送。"""
    from .report.pages import package

    _say("Pages 內容已準備好，還沒有推送", package(run, out))


@app.command()
def demo(out: Annotated[Path, typer.Option()] = Path("build/demo")) -> None:
    """用自造路網跑完整個流程，不取得任何外部資料。"""
    from .report.check import check
    from .report.render import render
    from .synthetic import DEMO_STATIONS, write_demo_network

    timer = StageTimer()
    work = out.parent / f".{out.name}-source"
    work.mkdir(parents=True, exist_ok=True)
    xml = write_demo_network(work / "demo.osm")
    stations = [Station(c, n, e, lat, lon) for c, n, e, lat, lon in DEMO_STATIONS]
    study = StudyConfig(stations=tuple(s.code for s in stations))
    info = build(
        Inputs(
            source=pbf.inspect(xml),
            stations=stations,
            study=study,
            roads=load_roads(CONFIG_DIR / "roads-v1.yaml"),
            snapshot="demo",
            data_kind="synthetic",
            source_meta={"license": "自造資料，無外部授權", "attribution": "合成資料"},
            cache_root=work,
        ),
        out,
    )
    analyze(out, sensitivity=True)
    render(out, out / "public")
    check(out)
    record_runtime(out, "demo", timer.stop())
    _say("合成示範完成", {**info, "open": str(out / "public" / "index.html")})


def main() -> None:
    try:
        app(standalone_mode=False)
    except typer.Exit as exc:
        sys.exit(exc.exit_code)
    except typer.Abort:
        sys.exit(1)
    except FormosaError as exc:
        kind = "設定錯誤" if isinstance(exc, ConfigError) else "失敗"
        typer.echo(f"{kind}（結束碼 {exc.exit_code}）：{exc}", err=True)
        sys.exit(exc.exit_code)
    except Exception as exc:
        # Typer／Click 的用法錯誤自帶 exit_code 2 與說明
        if hasattr(exc, "show") and hasattr(exc, "exit_code"):
            exc.show()
            sys.exit(exc.exit_code)
        raise


if __name__ == "__main__":
    main()
