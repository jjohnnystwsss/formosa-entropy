# 資料來源與授權

| 來源 | 用途 | 版本 | 授權 |
|---|---|---|---|
| [OpenStreetMap](https://www.openstreetmap.org/copyright)，由 [Geofabrik](https://download.geofabrik.de/asia/taiwan/) 提供臺灣檔 | 街道路網 | 標頭時間 2026-12-18T21:21:19Z，335,810,386 bytes，SHA-256 `a5c83daa12be00800da8a5ad9dddd005399f7b9748552790ad5251c125e7e0f4` | [ODbL 1.0](https://opendatacommons.org/licenses/odbl/1-0/) |
| [臺鐵車站基本資料集 33425](https://data.gov.tw/dataset/33425) | 六站座標 | SHA-256 `57f12bc23fddd89f712912b1f8bcf43684f594132f866c823f479244edeb2d03`，2026-12-19 取得 | [政府資料開放授權條款第 1 版](https://data.gov.tw/license) |

## 署名

- 街道資料：© OpenStreetMap contributors，連到 <https://www.openstreetmap.org/copyright>。每張地圖的圖檔內與頁面上都有標示。
- 車站座標：國營臺灣鐵路股份有限公司 [2024] 臺鐵車站基本資料集。此開放資料依政府資料開放授權條款進行公眾釋出，使用者於遵守本條款各項規定之前提下，得利用之。年份取自資料集在平臺上的最後更新日（2024-05-13）。

## 哪些檔案只留在本機

`data/`（PBF、抽出的 OSM XML）和 `build/*/` 的 `edges*.parquet`、`curve_segments.parquet` 都能重建路網，已列入 `.gitignore`，也不會複製到 `public/`。`fe check` 會擋下白名單以外的檔案類型。

`public/` 只有署名的點陣圖、彙總 CSV／JSON 和網頁。`cells.csv` 與 `bins.csv` 是 1 km 方格的統計值，無法還原路網；它們算不算 ODbL 的衍生資料庫，公開前仍應由發布者確認。

## 文獻閱讀狀態

| 文獻 | 讀了什麼 | 用在哪裡 |
|---|---|---|
| Boeing (2019)，[期刊頁](https://doi.org/10.1007/s41109-019-0189-1)，讀的是 [arXiv v4](https://arxiv.org/abs/1808.00600) | 摘要與方法中的方位、分箱、熵 | 分箱規則、與原論文的差異 |
| 王志弘（2018），陽明大學碩士論文，[全文 PDF](https://thesis.lib.nycu.edu.tw/server/api/core/bitstreams/278d2fea-d36c-4ad1-93e5-4049661724f8/content#page=56) | 印刷頁碼 31、32、43 到 45 | 臺北筆記 |
| 李俊緯（2012），成功大學碩士論文，[典藏頁](https://nckur.lib.ncku.edu.tw/handle/987654321/260635) | 只有摘要 | 臺南筆記 |
| 臺南路網歷史量化研究（國家圖書館 098NCKU5347042） | 沒有讀到，網站要求輸入驗證碼 | 未引用 |

沒有使用[中研院臺灣百年歷史地圖](https://gis.rchss.sinica.edu.tw/twhgis/)的圖層，只提供連結。
