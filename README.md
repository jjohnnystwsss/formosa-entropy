# Formosa Entropy

看似凌亂的城市，會不會是好幾片各自方正的街區？

這個專案量測臺灣六個車站（臺北、新竹、臺中、嘉義、臺南、高雄）周邊街道的方向分布，把整體方向熵 *H* 拆成「格內平均熵」和「位置與方向的互資訊 *I*」，再用重排對照和一系列設定變化檢查比較還成不成立。成果是一份可以離線打開的互動圖集。

[English summary](#english-summary)

![新竹與臺南車站周邊 4 km 的街道，顏色代表方位，每 90 度重複一輪](docs/images/hsinchu-tainan.png)

圖：新竹（左）與臺南（右），同色連成一片就是角度一致的街區。街道資料 [© OpenStreetMap contributors](https://www.openstreetmap.org/copyright)，ODbL 1.0。

## 先看結果

資料是 2026-12-18 的 OpenStreetMap 快照，視窗 4 km × 4 km，格寬 1 km，單位 nat。

| 站區 | 路段數 | *H* | *H_local* | *I* | 重排平均 | 超額差 |
|---|---:|---:|---:|---:|---:|---:|
| 臺北 | 2,892 | 3.049 | 2.535 | 0.514 | 0.128 | 0.386 |
| 新竹 | 842 | 3.374 | 2.740 | 0.634 | 0.266 | 0.368 |
| 臺中 | 2,190 | 3.191 | 2.561 | 0.630 | 0.095 | 0.535 |
| 嘉義 | 2,785 | 3.148 | 2.711 | 0.437 | 0.086 | 0.351 |
| 臺南 | 2,318 | 3.365 | 2.842 | 0.523 | 0.086 | 0.438 |
| 高雄 | 3,189 | 2.933 | 2.393 | 0.540 | 0.067 | 0.473 |

- 六站的 *I* 都高於各自 499 次重排的 97.5% 分位，位置和方向在這些視窗裡有關聯。這描述的是隨機配置，不是信賴區間。
- 新竹和臺南的 *H* 只差 0.009。新竹的 *I* 較高，扣掉重排平均後換成臺南較高。把彎道拆成短線算方位，新竹的 *I* 從 0.634 降到 0.483，也會落到臺南之後：新竹有 6 格路段偏少，少數長彎路影響很大。
- 視窗大小、分箱數、分箱起點、權重和彎道算法都會讓部分兩站比較翻轉，圖集逐項列出。
- 臺北對取料範圍敏感。市民大道高架是一條六、七公里長的路段，取料框太小會把它截短；框放大後 *H* 變成 3.068，*I* 幾乎不變。

這些數字描述車站周邊的固定視窗，不是城市排名，也不代表宜居性、交通或治理好壞。今天的道路角度也不能用來推定修路年代。

## 跑起來

需要 [uv](https://docs.astral.sh/uv/)。不想下載圖資，可以先跑合成示範：

```bash
uv sync --frozen
uv run fe demo --out build/demo
```

打開 `build/demo/public/index.html` 就能操作，不需要伺服器或網路。

真實資料約 336 MB：

```bash
uv run fe fetch --snapshot tw01
uv run fe build --snapshot tw01 --config configs/study-v1.yaml --out build/tw01 --offline
uv run fe analyze --run build/tw01 --sensitivity --offline
uv run fe report --run build/tw01 --out build/tw01/public --offline
uv run fe check --run build/tw01
```

- `fetch` 發現本機檔案的雜湊已相符時不會下載。也可以自己下載後放到 `data/raw/tw01/taiwan-latest.osm.pbf`，或用 `fe build --pbf 路徑` 指定。
- Geofabrik 的日期檔會輪替。拿不到同一版時，請在 `configs/snapshots-v1.yaml` 另立新名稱重算，不要覆寫 `tw01`。
- `fe analyze --stations 1210,4220` 只跑部分站，輸出會標成 partial。
- 結束碼：0 成功，2 參數無效，3 來源不完整，4 數值驗算失敗，5 報告或署名未通過。

建置在 8 核 M 系列 Mac 上約兩分鐘，尖峰記憶體約 2 GB。

## 方法

1. 從 PBF 串流取出 trunk 到 living_street 七類道路，排除 `area=yes` 與禁止進入的道路。
2. 用 OSMnx 建圖、簡化一次、轉成無向圖，算端點連線的真北方位。
3. 每條路段依沿線中點歸到一格，整段長度一半記在自己的方位，一半記在反方向。分 36 箱，正北在第一箱中央。
4. *H* = *H_local* + *I*。每格對 *I* 的貢獻相加等於 *I*。
5. 把格號在路段之間隨機對調 499 次，得到沒有位置關聯時的 *I*。
6. 一次改一個因素：視窗 2／4／6 km、格線平移半格、等權重、24／72 箱、方位加 5°、最短路段 0／30 m、彎道拆短線、取料範圍放大。

基準結果在同一批路段上和 `osmnx.bearing.orientation_entropy` 核對，最大差小於 1e-14 nat。

## 限制

- 單一時間點的 OSM，各地標示完整度不同。
- 分隔車道畫成兩條線時各算一次。
- 格子和視窗的大小、位置會影響結果（MAUP）。視窗變大時格數也變多，*I* 變大不等於空間差異變大。
- 不含歷史圖資。圖集裡臺北、臺南兩篇筆記把圖上觀察、文獻所述和仍需查證分開寫。

## 相關工作

- 方向熵的做法來自 [Boeing (2019)](https://doi.org/10.1007/s41109-019-0189-1)，工具是 [OSMnx](https://github.com/gboeing/osmnx)。該文比較 100 座城市，用的是不加權的簡化路網和按長度加權的未簡化路網；本專案是按長度加權的簡化路段，數字不能直接比較。
- 把同一方法用在其他地方的專案，例如 [morfologi-kota](https://github.com/andifathulms/morfologi-kota)（印尼）、[street-orientations](https://github.com/Ihsara/street-orientations)（芬蘭與越南）。
- 本專案的重點是格內與格間的分解、重排對照和設定敏感度，不宣稱首創。

## 開發

```bash
uv run playwright install chromium
uv run pytest -q
uv run ruff check .
```

CI 只用自造資料。`tests/snapshot` 在本機有 `build/tw01` 時才會執行，拿結果和先導試算比對。報告在 [docs/IMPLEMENTATION_REPORT.md](docs/IMPLEMENTATION_REPORT.md)。

## 授權

程式採 MIT。資料另有條款：街道資料 [© OpenStreetMap contributors](https://www.openstreetmap.org/copyright)（ODbL 1.0），車站座標依政府資料開放授權條款第 1 版。散布圖集前請先看 [DATA_SOURCES.md](DATA_SOURCES.md)。

## English summary

Street-orientation entropy puts every street in an area into one compass histogram, so a patchwork of tidy grids and a genuine mixture can look the same. Formosa Entropy splits overall entropy *H* into the average entropy within 1 km cells and the mutual information *I* between cell and direction, for identical windows around six railway stations in western Taiwan. A shuffled baseline and eleven one-factor variants show which comparisons survive a change of settings and which do not. `uv run fe demo --out build/demo` builds the whole atlas from a generated network with no downloads. Results describe fixed windows around stations; they are not city rankings and do not date any road.
