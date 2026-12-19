Formosa Entropy summary tables

These files contain information derived from OpenStreetMap
(https://www.openstreetmap.org/copyright), extract by Geofabrik, current to 2026-12-18.
(c) OpenStreetMap contributors. The files are made available under the Open Database
License (ODbL) 1.0: https://opendatacommons.org/licenses/odbl/1-0/

The method and code that derive them from the OpenStreetMap extract:
https://github.com/jjohnnystwsss/formosa-entropy

Station coordinates in manifest.json: Taiwan Railway Corporation, Ltd. [2024],
dataset 33425, Open Government Data License, version 1.0: https://data.gov.tw/license

summary.csv       one row per station, window and variant
cells.csv         one row per grid cell
bins.csv          one row per direction bin
permutations.csv  one row per shuffle
comparisons.csv   station pairs: difference and whether the order flips
summary.json      same values as summary.csv
manifest.json     source hash, settings and package versions
Entropies are in nats, lengths in metres unless the column name says km.
