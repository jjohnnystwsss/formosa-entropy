"""F10：以 file:// 開啟圖集，檢查離線、殘影、鍵盤、網址、手機寬度與數字一致。"""

import shutil

import pytest

from formosa_entropy.pipeline import read_table
from formosa_entropy.report.render import render

sync_api = pytest.importorskip("playwright.sync_api")

# 讓底圖解碼的延遲由測試控制：越早的請求越慢回來，最容易露出殘影。
SLOW_DECODE = """
window.__delays = [];
const real = HTMLImageElement.prototype.decode;
HTMLImageElement.prototype.decode = async function () {
  const wait = window.__delays.length ? window.__delays.shift() : 0;
  await real.call(this);
  await new Promise((done) => setTimeout(done, wait));
};
"""


@pytest.fixture(scope="module")
def atlas(demo_run_master, tmp_path_factory):
    run = shutil.copytree(demo_run_master, tmp_path_factory.mktemp("atlas") / "run")
    render(run, run / "public")
    return run


@pytest.fixture(scope="module")
def browser():
    with sync_api.sync_playwright() as p:
        try:
            instance = p.chromium.launch()
        except sync_api.Error as exc:
            pytest.skip(f"沒有可用的 Chromium：{exc.message.splitlines()[0]}")
        yield instance
        instance.close()


@pytest.fixture
def open_page(browser, atlas):
    contexts, problems = [], []

    def go(fragment="", width=1280, height=900):
        context = browser.new_context(viewport={"width": width, "height": height})
        contexts.append(context)
        context.set_default_timeout(15_000)
        page = context.new_page()
        page.add_init_script(SLOW_DECODE)
        page.on("pageerror", lambda e: problems.append(str(e)))
        page.on("console", lambda m: problems.append(m.text) if m.type == "error" else None)
        page.on(
            "request",
            lambda r: None if r.url.startswith("file://") else problems.append(f"連外 {r.url}"),
        )
        page.goto((atlas / "public" / "index.html").as_uri() + fragment)
        settled(page)
        return page

    yield go
    for context in contexts:
        context.close()
    assert problems == []


def settled(page):
    page.wait_for_function(
        "document.querySelector('#results[data-setting]')"
        " && !document.querySelector('#results').hasAttribute('aria-busy')"
    )


def setting(page, zone="results"):
    return page.get_attribute(f"#{zone}", "data-setting")


def full(value):
    """和頁面一樣的未捨入字串：JavaScript 與 Python 都輸出最短可還原的十進位。"""
    number = float(value)
    text = str(int(number)) if number.is_integer() else repr(number)
    return text.replace("-", "−")


def test_opens_offline_from_disk(open_page):
    page = open_page()
    assert page.locator(".station").count() == 2
    assert page.locator(".map img").evaluate_all("xs => xs.every(x => x.naturalWidth === 1200)")
    assert page.locator(".banner").first.is_visible()
    assert setting(page) == "9001|9002|4000|primary"


def test_latest_choice_wins_without_stale_values(open_page):
    page = open_page()
    # 三次切換，前面的故意比較慢：2 km 600 ms、6 km 300 ms、回到 4 km 半格 50 ms
    page.evaluate("window.__delays = [600, 600, 300, 300, 50, 50]")
    page.locator("input[name=side][value='2000']").check()
    busy = page.locator("#results")
    assert busy.get_attribute("aria-busy") == "true"
    for zone in ("results", "null", "scale", "flips"):
        assert page.locator(f"#{zone}").inner_text() == ""  # 舊結果立刻清空
    page.locator("input[name=side][value='6000']").check()
    page.locator("input[name=side][value='4000']").check()
    settled(page)
    for wait in (0, 400, 500):
        page.wait_for_timeout(wait)
        assert setting(page) == "9001|9002|4000|primary"
        assert setting(page, "null") == "9001|9002|4000|primary"
        assert page.locator("[data-null]").get_attribute("data-null") == "shown"
        assert page.locator(".map img").first.get_attribute("src") == "maps/9001-4000-color.png"
        assert page.locator(".station").count() == 2


def test_settings_without_permutation_say_so(open_page):
    page = open_page()
    assert "重排平均" in page.locator("#null").inner_text()
    page.locator("input[name=side][value='6000']").check()
    settled(page)
    text = page.locator("#null").inner_text()
    assert "此設定未做重排" in text
    assert "重排平均" not in text
    assert page.locator("input[name=grid][value='grid_half_shift']").is_disabled()
    assert page.locator(".station").first.locator("[data-cell]").count() == 36


def test_numbers_match_downloads(open_page, atlas):
    page = open_page()
    summary = read_table(atlas, "summary.csv").set_index(["station_code", "side_m", "variant_id"])
    page.locator("input[name=grid][value='grid_half_shift']").check()
    settled(page)
    page.locator("#results summary", has_text="兩站完整數字").click()
    rows = page.get_by_role("region", name="兩站完整數字").locator("tbody tr")
    shown = {
        r[0]: r[1:3]
        for r in rows.evaluate_all("xs => xs.map(x => [...x.children].map(c => c.textContent))")
    }
    a, b = (summary.loc[(c, 4000, "grid_half_shift")] for c in ("9001", "9002"))
    for label, column in (
        ("路段數", "n_edges"),
        ("整段路長（km）", "length_km"),
        ("整體方向熵 H", "h_nats"),
        ("格內平均熵 H_local", "local_h_nats"),
        ("互資訊 I", "mi_nats"),
    ):
        assert shown[label] == [full(a[column]), full(b[column])]
    page.locator("#variants input[type=checkbox]").check()
    page.locator("input[name=metric][value='mi_nats']").check()
    cells = page.locator("#variants tbody td").all_inner_texts()
    order = page.evaluate("window.FE_DATA.variants.map(v => [v.side, v.id])")
    expected = [
        full(summary.loc[(code, side, variant), "mi_nats"])
        for side, variant in order
        for code in ("9001", "9002")
    ]
    assert cells == expected


def test_cell_layers_and_selection_follow_the_grid(open_page):
    page = open_page()
    page.locator("input[name=layer][value='contrib']").check()
    settled(page)
    first = page.locator(".station").first
    values = first.locator("[data-cell]").evaluate_all(
        "xs => xs.filter(x => !x.classList.contains('empty'))"
        ".map(x => parseFloat(x.textContent.replace('−', '-')))"
    )
    shown = page.evaluate(
        "window.FE_DATA.settings['9001|4000|primary'].cells.map(c=>c.contribution)"
    )
    assert sum(values) == pytest.approx(sum(x or 0 for x in shown), abs=0.001 * len(values))
    cell = first.locator("[data-cell='9']")
    cell.click()
    assert cell.get_attribute("aria-pressed") == "true"
    detail = first.locator(".cell-rose").inner_text()
    assert "有效樣本量" in detail
    # 換格線後格號意義不同，選取必須清掉
    page.locator("input[name=grid][value='grid_half_shift']").check()
    settled(page)
    assert page.locator("[aria-pressed='true'][data-cell]").count() == 0
    assert "點地圖上的格子" in page.locator(".cell-rose").first.inner_text()


def test_keyboard_only(open_page):
    page = open_page()
    page.keyboard.press("Tab")
    assert page.evaluate("document.activeElement.className") == "skip"
    page.locator("#opening-toggle").focus()
    page.keyboard.press("Space")
    assert page.locator("#opening-toggle").get_attribute("aria-pressed") == "true"
    assert "0.693" in page.locator("#opening-plates").inner_text()
    page.locator("input[name=side][value='4000']").focus()
    page.keyboard.press("ArrowLeft")
    settled(page)
    assert setting(page) == "9001|9002|2000|primary"
    assert page.evaluate("document.activeElement.value") == "2000"  # 焦點沒有跑掉
    cells = page.locator(".station").first.locator("[data-cell]")
    assert cells.evaluate_all("xs => xs.filter(x => x.tabIndex === 0).length") == 1
    cells.first.focus()
    page.keyboard.press("ArrowUp")  # 往北一格
    page.keyboard.press("ArrowRight")
    assert page.evaluate("document.activeElement.dataset.cell") == "3"
    page.keyboard.press("ArrowRight")  # 已在東緣，不可繞到下一列
    assert page.evaluate("document.activeElement.dataset.cell") == "3"
    page.keyboard.press("Enter")
    assert page.evaluate("document.activeElement.getAttribute('aria-pressed')") == "true"
    assert "ca=3" in page.url


def test_selected_option_stays_readable_on_hover(open_page):
    page = open_page()
    option = page.locator("#seg-side label", has=page.locator("input:checked"))
    option.hover()
    look = option.locator("span").evaluate(
        "x => [getComputedStyle(x).color, getComputedStyle(x).backgroundColor]"
    )
    assert look == ["rgb(255, 255, 255)", "rgb(28, 43, 54)"]


def test_north_is_up(open_page):
    page = open_page()
    tops = (
        page.locator(".station")
        .first.locator("[data-cell]")
        .evaluate_all("xs => [xs[0], xs[12]].map(x => x.getBoundingClientRect().top)")
    )
    assert tops[0] > tops[1]  # row 0 在南側，畫面上必須在下方


def test_shared_url_restores_everything(open_page):
    page = open_page("#a=9002&b=9001&side=4000&grid=grid_half_shift&layer=neff&style=line&ca=7")
    assert setting(page) == "9002|9001|4000|grid_half_shift"
    assert page.locator("input[name=layer][value='neff']").is_checked()
    assert page.locator(".map img").first.get_attribute("src") == "maps/9002-4000-line.png"
    assert (
        page.locator(".station").first.locator("[data-cell='7']").get_attribute("aria-pressed")
        == "true"
    )
    page.locator("#swap").click()
    settled(page)
    assert setting(page) == "9001|9002|4000|grid_half_shift"
    assert "a=9001" in page.url


def test_bad_url_falls_back(open_page):
    page = open_page("#a=0000&b=9001&side=123&grid=zzz&ca=999")
    assert setting(page) == "9001|9002|4000|primary"


def test_phone_width_stacks_without_overflow(open_page):
    page = open_page(width=390, height=844)
    assert page.evaluate("document.documentElement.scrollWidth - innerWidth") <= 0
    boxes = page.locator(".station").evaluate_all(
        "xs => xs.map(x => { const b = x.getBoundingClientRect(); return [b.left, b.top]; })"
    )
    assert boxes[0][0] == boxes[1][0]
    assert boxes[0][1] < boxes[1][1]
    small = page.locator(".controls input, .controls select, .controls button").evaluate_all(
        "xs => xs.map(x => x.getBoundingClientRect().height).filter(h => h < 36).length"
    )
    assert small == 0


def test_missing_map_shows_message_and_no_old_values(open_page):
    page = open_page()
    page.evaluate(
        "() => { HTMLImageElement.prototype.decode = () => Promise.reject(new Error('broken')); }"
    )
    page.locator("input[name=side][value='2000']").check()
    settled(page)
    assert "底圖讀取失敗" in page.locator("#results").inner_text()
    assert page.locator(".station").count() == 0
