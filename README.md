# Formosa Entropy

[繁體中文](README.zh-TW.md)

**Could a city that looks disordered be several tidy grids side by side?**

**[Open the results page](https://jjohnnystwsss.github.io/formosa-entropy/en.html)** · [Interactive atlas, in Traditional Chinese](https://jjohnnystwsss.github.io/formosa-entropy/)

Formosa Entropy measures which way streets run around six railway stations in Taiwan, then asks how much of the apparent disorder comes from neighbourhoods that each follow their own angle. It splits street-orientation entropy into a within-neighbourhood part and a between-neighbourhood part, compares the result with a shuffled baseline, and reports which conclusions change when the settings do.

![Streets within 2 km of Hsinchu and Tainan stations, coloured by bearing. Each map shows several patches of a single colour.](docs/images/hsinchu-tainan.en.png)

*Hsinchu and Tainan, 4 km × 4 km around each station. Colours repeat every 90°, so a regular grid shows as one colour. Map data [© OpenStreetMap contributors](https://www.openstreetmap.org/copyright), ODbL 1.0.*

## What it finds

Entropy *H* is how spread out the street bearings are. *H_local* is the average entropy inside 1 km cells. *I* = *H* − *H_local* is the mutual information between cell and bearing: how much knowing the cell tells you about a street's direction. Units are nats.

| Station | Segments | *H* | *H_local* | *I* | Shuffled mean | Excess |
|---|---:|---:|---:|---:|---:|---:|
| Taipei | 2,892 | 3.049 | 2.535 | 0.514 | 0.128 | 0.386 |
| Hsinchu | 842 | 3.374 | 2.740 | 0.634 | 0.266 | 0.368 |
| Taichung | 2,190 | 3.191 | 2.561 | 0.630 | 0.095 | 0.535 |
| Chiayi | 2,785 | 3.148 | 2.711 | 0.437 | 0.086 | 0.351 |
| Tainan | 2,318 | 3.365 | 2.842 | 0.523 | 0.086 | 0.438 |
| Kaohsiung | 3,189 | 2.933 | 2.393 | 0.540 | 0.067 | 0.473 |

*4 km window, 1 km cells, OpenStreetMap extract of 18 December 2026.*

- **Location matters at all six stations.** *I* is above the 97.5th percentile of 499 shuffles everywhere.
- **The same entropy can hide different structure, and the baseline matters.** Hsinchu and Tainan differ by 0.009 in *H*. Hsinchu has the higher *I*, but it also has the fewest segments, which inflates *I* by itself. After subtracting the shuffled mean, Tainan is higher.
- **Some comparisons depend on the settings.** Across eleven one-at-a-time changes, the order of two stations flips in 14 of 165 comparisons of *H* and 19 of 165 comparisons of *I*. Splitting curved roads into short pieces lowers Hsinchu's *I* from 0.634 to 0.483, below Tainan's 0.503.
- **Taipei is sensitive to the extract boundary.** The baseline extract cuts short a 7 km elevated road. With a wider one, *H* is 3.068 instead of 3.049, and *I* barely moves.

These figures describe fixed windows around stations. They are not rankings of cities, and the angle of a street today does not tell you when it was built.

## Try it

You need [uv](https://docs.astral.sh/uv/). The demo builds the whole atlas from a generated street network, with no downloads of map data:

```bash
git clone https://github.com/jjohnnystwsss/formosa-entropy.git
cd formosa-entropy
uv sync --frozen
uv run fe demo --out build/demo
```

Open `build/demo/public/en.html` for the English summary, or `build/demo/public/index.html` for the interactive atlas. Both work straight from disk, without a server or network access. The atlas interface is in Traditional Chinese; the English page explains the controls.

To reproduce the table above, using a 336 MB extract of Taiwan:

```bash
uv run fe fetch --snapshot tw01
uv run fe build --snapshot tw01 --config configs/study-v1.yaml --out build/tw01 --offline
uv run fe analyze --run build/tw01 --sensitivity --offline
uv run fe report --run build/tw01 --out build/tw01/public --offline
uv run fe check --run build/tw01
```

This takes about two minutes and 2 GB of memory on an 8-core Apple Silicon Mac. Geofabrik rotates its dated files. If this one is gone, register the newer file under a new name in `configs/snapshots-v1.yaml`; the results will differ. `fe build --pbf PATH` uses a file you already have.

Exit codes: 0 success, 2 invalid arguments, 3 incomplete source, 4 failed numerical check, 5 failed report or attribution check.

## How it works

1. Stream seven road classes, `trunk` to `living_street`, out of the extract with pyosmium. Private and restricted roads are dropped.
2. Build and simplify the graph once with OSMnx and make it undirected. A segment's bearing is the line between its two ends.
3. Assign each segment to the cell that holds its midpoint. Weight it by length: half to its bearing, half to the opposite one. There are 36 bins, with north in the middle of the first.
4. Compute *H*, *H_local* and *I*. Each cell's contribution to *I* adds up to the total.
5. Shuffle the cell labels among segments 499 times, keeping bearings and lengths fixed, to get the *I* expected when location carries no information.
6. Change one setting at a time: window of 2, 4 or 6 km, grid shifted by half a cell, equal weights, 24 or 72 bins, bearings offset by 5°, minimum length of 0 or 30 m, curved roads split, wider extract.

### How the numbers are checked

- *H* matches `osmnx.bearing.orientation_entropy` on the same segments to within 1e-14 nats for all 18 station and window pairs. *H_local* is recomputed cell by cell with the same function.
- Conservation, symmetry and bounds are verified on every run, and `fe check` recomputes them from the exported CSV files.
- The baseline table and shuffled means reproduce a separate calculation made before this package was written, to the six decimals it recorded.
- Browser tests open the atlas offline and check that fast switching does not leave old values on screen.

More detail, including resource use and what has not been tested, is in the [implementation report](docs/IMPLEMENTATION_REPORT.md) (in Chinese).

## Limits

- One moment in time, from volunteers whose coverage varies by place.
- A divided road drawn as two lines counts twice.
- A long curved road gets one bearing and gives all its length to one cell. The curved-road variant exists to expose this.
- Results depend on the size and position of the cells, the [modifiable areal unit problem](https://gistbok-ltb.ucgis.org/current/concept/FC-07-026). Larger windows also have more cells, so a larger *I* there does not mean greater spatial difference.
- The shuffled range describes random placement. It is not a confidence interval for a city.
- There is no historical map data here.

## Related work

- [Boeing (2019)](https://doi.org/10.1007/s41109-019-0189-1) compared 100 cities with street-orientation entropy, and [OSMnx](https://github.com/gboeing/osmnx) implements the measure. That study uses unweighted simplified networks and length-weighted unsimplified ones. This project weights simplified segments by length, so its figures are not directly comparable.
- Others have applied the method elsewhere, for example [morfologi-kota](https://github.com/andifathulms/morfologi-kota) in Indonesia and [street-orientations](https://github.com/Ihsara/street-orientations) in Finland and Vietnam.
- This project concentrates on the split within and between cells, the shuffled baseline and the sensitivity checks. It does not claim to be the first to do any of these.

## Development

```bash
uv run playwright install chromium
uv run pytest -q
uv run ruff check .
```

CI uses generated data only. Tests in `tests/snapshot` run when `build/tw01` exists. Code comments and docstrings are in Chinese.

## Licence and citation

The code is under the [MIT licence](LICENSE). The data is not: street data is [© OpenStreetMap contributors](https://www.openstreetmap.org/copyright) under the ODbL 1.0, and station coordinates come from Taiwan Railway Corporation under the Open Government Data License. See [DATA_SOURCES.md](DATA_SOURCES.md) before you redistribute any output. To cite the project, use [CITATION.cff](CITATION.cff).
