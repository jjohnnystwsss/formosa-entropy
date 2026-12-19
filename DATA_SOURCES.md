# Data sources and licences

| Source | Used for | Version | Licence |
|---|---|---|---|
| [OpenStreetMap](https://www.openstreetmap.org/copyright), Taiwan extract by [Geofabrik](https://download.geofabrik.de/asia/taiwan/) | Street network | Header time 2026-12-18T21:21:19Z, 335,810,386 bytes, SHA-256 `a5c83daa12be00800da8a5ad9dddd005399f7b9748552790ad5251c125e7e0f4` | [ODbL 1.0](https://opendatacommons.org/licenses/odbl/1-0/) |
| [Basic station information dataset, 33425](https://data.gov.tw/dataset/33425) (臺鐵車站基本資料集) | Coordinates of the six stations | SHA-256 `57f12bc23fddd89f712912b1f8bcf43684f594132f866c823f479244edeb2d03`, retrieved 2026-12-19 | [Open Government Data License, version 1.0](https://data.gov.tw/license) |

## Attribution

**Street data.** © OpenStreetMap contributors, available under the Open Database License, with a link to <https://www.openstreetmap.org/copyright>. The credit is drawn into every map image and repeated as a link beside each map.

**Station coordinates.** 國營臺灣鐵路股份有限公司 [2024] 臺鐵車站基本資料集。此開放資料依政府資料開放授權條款 (Open Government Data License) 進行公眾釋出，使用者於遵守本條款各項規定之前提下，得利用之。 The year is that of the dataset's last update on the platform, 13 May 2024.

## How the published output meets the ODbL

This is the project's reading of the licence, not legal advice.

| Clause | What it asks for | What the project does |
|---|---|---|
| 4.3 | A notice with any publicly used produced work, naming the source and the licence | Map images, every page footer and the images in this repository carry the credit. Pages link to the copyright page and the licence text |
| 4.2, 4.4 | Derivative databases stay under the ODbL, with the notice where users will look | The summary tables are 1 km statistics from which the network cannot be rebuilt. To avoid doubt they are offered under ODbL 1.0, stated in `data/README.txt` next to the files and in the page footer |
| 4.6 | When a produced work comes from a derivative database, offer that database or the method that makes it | The filtered and simplified network is made entirely by the code in this repository, from a source file identified by its SHA-256. Page footers and `data/README.txt` link here |

The last row only holds while this repository is public, so the repository has to be opened before or together with the atlas.

`fe check` fails if a map lacks the credit, a page lacks the licence or repository link, or `data/README.txt` is missing.

## What stays on the local machine

`data/` (the extract and intermediate OSM XML) and `edges*.parquet` and `curve_segments.parquet` under `build/` can rebuild the street network. They are ignored by git and never copied to `public/`; `fe check` rejects any file type outside a short list.

## Literature behind the two reading notes

| Work | What was read | Used for |
|---|---|---|
| Boeing (2019), [article](https://doi.org/10.1007/s41109-019-0189-1), read as [arXiv v4](https://arxiv.org/abs/1808.00600) | Abstract and the method section on bearings, bins and entropy | Binning rule, differences from that study |
| 王志弘 (2018), master's thesis, National Yang-Ming University, [PDF](https://thesis.lib.nycu.edu.tw/server/api/core/bitstreams/278d2fea-d36c-4ad1-93e5-4049661724f8/content#page=56) | Printed pages 31, 32 and 43 to 45 | Taipei note |
| 李俊緯 (2012), master's thesis, National Cheng Kung University, [record](https://nckur.lib.ncku.edu.tw/handle/987654321/260635) | Abstract only | Tainan note |
| Quantitative history of Tainan's street network, thesis 098NCKU5347042 | Not read; the library site asks for a CAPTCHA | Not cited |

No layer from Academia Sinica's [century of historical maps](https://gis.rchss.sinica.edu.tw/twhgis/) is used; the atlas only links to it.
