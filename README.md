# japan-railway-stations

Every railway station in Japan (JR, private and public railways, subways,
trams, monorails, people movers and cable cars), with romaji, harvested
monthly into [stations.json](stations.json).

## Tracking

The repo uses [git scraping](https://simonwillison.net/2020/Oct/9/git-scraping/):
a GitHub Action runs on the 2nd of each month (04:23 in Japan), harvests the
stations, and commits them if anything changed. The commit message lists
stations that opened, closed, were renamed, moved more than 100 m or got new
romaji, followed by every field that changed
([csv-diff](https://github.com/simonw/csv-diff)), so the history doubles as a
feed of changes: [Atom](https://github.com/mwalker/japan-railway-stations/commits/main.atom).

### Map

[Every station on a map](https://lite.datasette.io/?install=datasette-cluster-map&json=https://github.com/mwalker/japan-railway-stations/blob/main/stations.json&metadata=https://raw.githubusercontent.com/mwalker/japan-railway-stations/main/metadata.json&pk=stations.station_id#/data/stations?_facet_array=companies&_facet_array=operator_types),
using [Datasette Lite](https://github.com/simonw/datasette-lite) and
[datasette-cluster-map](https://datasette.io/plugins/datasette-cluster-map),
which load the latest `stations.json` into your browser. Filter or facet the
table (by company, or by operator type to see just the Shinkansen, say) and
the map follows.

### HARD OFF shops near stations

[Every HARD OFF group shop with its nearest station](https://lite.datasette.io/?install=datasette-geojson-map&sql=https://github.com/mwalker/japan-railway-stations/blob/main/datasette/hardoff-near-stations.sql&json=https://github.com/mwalker/japan-railway-stations/blob/main/stations.json&json=https://github.com/mwalker/hardoff-shops/blob/main/hardoff-shops.json#/data/hardoff_near_stations?_size=max&_facet=band&_facet=brand&_facet=prefecture),
loading this repo's stations and [hardoff-shops](https://github.com/mwalker/hardoff-shops)
together. Each shop in Japan gets the station nearest to it, as the crow
flies, and a `band`: `0-400`, `400-800`, `800-1200`, `1200-1600` (metres) or
`1600+` (no station within 1,600 m, so no station either). Facet by band and
brand, say, and the map shows them, each pin coloured by band: green (0-400),
light green (400-800), yellow (800-1200), orange (1200-1600), red (1600+).
For example, [Hard Offs within 400 m of a station](https://lite.datasette.io/?install=datasette-geojson-map&sql=https://github.com/mwalker/japan-railway-stations/blob/main/datasette/hardoff-near-stations.sql&json=https://github.com/mwalker/japan-railway-stations/blob/main/stations.json&json=https://github.com/mwalker/hardoff-shops/blob/main/hardoff-shops.json#/data/hardoff_near_stations?band=0-400&brand=hard_off&_size=max&_facet=prefecture).
The shop's own directions (`access`) are alongside: they usually name the
same station, or a bigger one a little further off. To keep to one company's stations, filter `station_companies` with
"contains" (`station_companies__contains=東武鉄道`).

The map is [datasette-geojson-map](https://github.com/eyeseast/datasette-geojson-map),
which colours each pin by the view's `marker-color` column, unlike
datasette-cluster-map. It maps only the page of rows shown, so keep
`_size=max` in the URL: that's up to 1,000 rows, so all of them once you
filter by band, brand or prefecture, but not quite all 1,121 shops.

`hardoff_near_stations` is a view, from [datasette/hardoff-near-stations.sql](datasette/hardoff-near-stations.sql),
which Datasette Lite creates (`?sql=`) before loading the two JSON files, so
it's worked out afresh in your browser from the latest of each. It takes
about 30 ms there. (Datasette's array facets, `_facet_array`, return nothing
on it, so facet by `station` rather than by `station_companies`.)

## Data

`stations.json` is a list of stations sorted by `station_id`:

| Field | |
|---|---|
| `station_id` | N02's station group code: a station served by several lines or companies is one station |
| `name` | Name, as in N02, e.g. `新宿` (without 駅) |
| `name_kana` | Reading in hiragana, from Wikidata, e.g. `しんじゅく`; missing for about a fifth of stations |
| `name_romaji` | Romaji, from the station's English label in Wikidata (as Wikipedia writes it), less " Station", e.g. `Ōmiya` |
| `name_ascii` | `name_romaji` without macrons and with plain punctuation, e.g. `Omiya`, for searching |
| `lat`, `lng` | Middle of the station's platforms in N02 (JGD2011, which matches WGS84 to within a metre or so) |
| `companies` | Operating companies, e.g. `["東日本旅客鉄道", "東武鉄道"]` |
| `lines` | Lines, each with its company, e.g. `山手線 (東日本旅客鉄道)` |
| `operator_types` | `新幹線`, `JR在来線`, `公営鉄道` (public), `民営鉄道` (private), `第三セクター` (third sector) |
| `railway_types` | `普通鉄道` (railway), `軌道` (tram), `鋼索鉄道` (cable car), the monorails, people movers (`案内軌条式`) and the maglev (`浮上式`) |
| `wikidata` | The station's Wikidata item, e.g. `Q801447` |

A few stations' romaji are Wikipedia's English names rather than romaji
(`Tokyo Big Sight`, `Kobe Airport`). Some Wikidata items cover two N02
stations: N02 sometimes splits a station Wikidata has as one (東京, 池袋).

`metadata.json` describes the data and its sources for Datasette.

## Sources

- **Stations, lines, companies and coordinates**:
  [国土数値情報（鉄道データ）](https://nlftp.mlit.go.jp/ksj/gml/datalist/KsjTmplt-N02-2025.html)
  (National Land Numerical Information, railway data, N02) from Japan's
  Ministry of Land, Infrastructure, Transport and Tourism. It's published
  once a year, in spring, as of the 31st of December before: N02-25 is as of
  2025-12-31. So most months nothing changes, and a new edition arrives as one
  big commit. Licensed [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/deed.ja):
  「国土数値情報（鉄道データ）」（国土交通省）を加工して作成.
- **Romaji, kana and Wikidata ids**: [Wikidata](https://www.wikidata.org/)
  (CC0), so they follow edits to Wikidata (and Wikipedia's article titles)
  month by month.

## How it works

`stations.py`:

1. downloads the newest N02 edition (trying this year's, then last year's…);
2. groups its rows (one per station per line, 10,234 of them) into stations
   by group code, and takes the middle of each station's platforms;
3. queries Wikidata for every railway station and tram stop in Japan, at
   [query.wikidata.org](https://query.wikidata.org/), or at
   [QLever](https://qlever.dev/wikidata) when that fails;
4. matches each station to the nearest Wikidata item with the same Japanese
   name within 1.5 km (ignoring 駅 and 停留場, ヶ/ケ, and a company name in
   front), or failing that to the nearest item within 150 m whose name shares
   a character with it (鷹巣 and 鷹ノ巣駅). About 99.7% of stations match;
   the rest have no romaji.

If neither Wikidata endpoint answers, each station keeps its romaji, kana
and Wikidata id from the last harvest, so an outage doesn't look like every
station losing its romaji. The run fails without writing anything if N02 has
fewer than 8,500 stations, fewer than 85% match Wikidata, or Wikidata is down
and there's no last harvest.

N02's group codes are stable from one edition to the next, but not entirely:
a station that's regrouped (as 敦賀 and 金沢 were between N02-24 and
N02-25) shows up as one station closing and another opening.

## Usage

With [uv](https://docs.astral.sh/uv/) (dependencies are inline in the scripts):

```
uv run stations.py                         # writes stations-<today>.json and metadata.json
uv run stations.py --n02 N02-25_GML.zip    # from a downloaded N02 zip
uv run stations.py --no-wikidata           # keep romaji from stations.json
uv run scripts/generate-commit-message.py  # compare today's file with stations.json
```
