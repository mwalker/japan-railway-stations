# /// script
# requires-python = ">=3.13"
# dependencies = [
#     "requests",
# ]
# ///

"""
Harvest every railway station in Japan to a JSON file.

Stations come from MLIT's National Land Numerical Information railway data
(国土数値情報 鉄道データ, N02), published once a year. It has a row for each
station on each line, with the line, its operator and the platform's shape;
rows for one station (Shinjuku has 11, across five companies) share a group
code, which becomes the station's id here. A station's point is the middle
of its platforms.

N02 has no romaji, so each station is matched to Wikidata by name within
1.5 km, for its English label (the romaji, as Wikipedia writes it), its kana
and its Wikidata id. Wikidata is queried at query.wikidata.org, or at QLever
(qlever.dev) when that fails, which it often does. If both fail, each station
keeps the Wikidata fields of the previous harvest, so a Wikidata outage
doesn't show up as every station losing its romaji.

The run fails, writing nothing, if too few stations are found or too few
match Wikidata (a sign that one of the sources changed).

Usage:
    uv run stations.py [--output FILE] [--previous FILE] [--metadata FILE]
                       [--n02 ZIP] [--no-wikidata]

Writes stations-YYYY-MM-DD.json by default, and metadata.json for Datasette.
"""

import argparse
import io
import json
import math
import re
import sys
import time
import unicodedata
import zipfile
from collections import defaultdict
from datetime import date
from pathlib import Path

import requests

N02_URL = "https://nlftp.mlit.go.jp/ksj/gml/data/N02/N02-{yy}/N02-{yy}_GML.zip"
N02_PAGE = "https://nlftp.mlit.go.jp/ksj/gml/datalist/KsjTmplt-N02-20{yy}.html"
SPARQL_ENDPOINTS = [
    "https://query.wikidata.org/sparql",
    "https://qlever.dev/api/wikidata",
]
USER_AGENT = (
    "japan-railway-stations/1.0 "
    "(https://github.com/mwalker/japan-railway-stations; git scraper)"
)

MIN_STATIONS = 8500
MIN_MATCHED = 0.85  # share of stations that must match Wikidata
MATCH_KM = 1.5
NEARBY_KM = 0.15  # for a station no name matches: see match()

# Code lists from the N02 schema (KsjAppSchema-N02-v3_1.xsd).
OPERATOR_TYPES = {
    "1": "新幹線",
    "2": "JR在来線",
    "3": "公営鉄道",
    "4": "民営鉄道",
    "5": "第三セクター",
}
# 11-17 are railways under the Railway Business Act, 21-25 tramways
# (軌道) under the Tramway Act. 普通鉄道JR is folded into 普通鉄道: the
# operator type already says JR.
RAILWAY_TYPES = {
    "11": "普通鉄道",
    "12": "普通鉄道",
    "13": "鋼索鉄道",
    "14": "懸垂式鉄道",
    "15": "跨座式鉄道",
    "16": "案内軌条式鉄道",
    "17": "無軌条鉄道",
    "21": "軌道",
    "22": "懸垂式モノレール",
    "23": "跨座式モノレール",
    "24": "案内軌条式",
    "25": "浮上式",
}

# Railway stations and tram stops (Wikidata files most tram stops only
# under the latter), with their coordinates. Prefixes are spelled out for
# QLever, which doesn't predefine them.
SPARQL = """
PREFIX wd: <http://www.wikidata.org/entity/>
PREFIX wdt: <http://www.wikidata.org/prop/direct/>
PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>
SELECT ?item ?ja ?en ?kana ?coord ?closed WHERE {
  VALUES ?class { wd:Q55488 wd:Q2175765 }
  ?item wdt:P31/wdt:P279* ?class .
  ?item wdt:P17 wd:Q17 .
  ?item wdt:P625 ?coord .
  OPTIONAL { ?item rdfs:label ?ja FILTER(LANG(?ja) = "ja") }
  OPTIONAL { ?item rdfs:label ?en FILTER(LANG(?en) = "en") }
  OPTIONAL { ?item wdt:P1814 ?kana }
  OPTIONAL { ?item wdt:P576|wdt:P3999|wdt:P582 ?closed }
}
"""

session = requests.Session()
session.headers["User-Agent"] = USER_AGENT


def log(*args) -> None:
    print(*args, file=sys.stderr)


# --- N02 -------------------------------------------------------------------


def find_n02() -> tuple[str, str]:
    """The newest edition's two-digit year and zip URL. Edition N02-25
    is as of 31 December 2025 and was published in spring 2026, so the
    newest is usually last year's."""
    this_year = date.today().year % 100
    for yy in range(this_year, this_year - 4, -1):
        url = N02_URL.format(yy=f"{yy:02d}")
        r = session.head(url, timeout=60, allow_redirects=True)
        if r.status_code == 200 and "zip" in r.headers.get("content-type", ""):
            return f"{yy:02d}", url
    raise SystemExit("No N02 edition found in the last four years")


def read_n02(source: str) -> tuple[str, list[dict]]:
    """(edition, station features) from a zip URL or a local zip."""
    if source.startswith("http"):
        log(f"Downloading {source}")
        r = session.get(source, timeout=300)
        r.raise_for_status()
        data = r.content
    else:
        data = Path(source).read_bytes()
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        names = [n for n in z.namelist()
                 if re.search(r"UTF-8/N02-\d+_Station\.geojson$", n)]
        if not names:
            raise SystemExit(f"No UTF-8 station GeoJSON in {source}")
        edition = re.search(r"N02-(\d+)_Station", names[0])[1]
        features = json.loads(z.read(names[0]))["features"]
    return edition, features


def group_stations(features: list[dict]) -> dict[str, dict]:
    """One station per N02 group code."""
    groups: dict[str, list[dict]] = defaultdict(list)
    for f in features:
        groups[f["properties"]["N02_005g"]].append(f)

    stations = {}
    for gid, fs in groups.items():
        points = [tuple(c) for f in fs for c in f["geometry"]["coordinates"]]
        props = [f["properties"] for f in fs]
        names = sorted({p["N02_005"] for p in props})
        if len(names) > 1:
            log(f"Group {gid} has several names: {names}; using {names[0]}")
        stations[gid] = {
            "station_id": gid,
            "name": names[0],
            "lng": round(sum(p[0] for p in points) / len(points), 6),
            "lat": round(sum(p[1] for p in points) / len(points), 6),
            "companies": unique(p["N02_004"] for p in props),
            "lines": unique(f"{p['N02_003']} ({p['N02_004']})" for p in props),
            "operator_types": unique(
                OPERATOR_TYPES.get(p["N02_002"], p["N02_002"])
                for p in sorted(props, key=lambda p: p["N02_002"])),
            "railway_types": unique(
                RAILWAY_TYPES.get(p["N02_001"], p["N02_001"])
                for p in sorted(props, key=lambda p: p["N02_001"])),
        }
    return stations


def unique(values) -> list[str]:
    """In first-seen order."""
    return list(dict.fromkeys(values))


# --- Wikidata --------------------------------------------------------------


def query_wikidata() -> list[dict] | None:
    """SPARQL result rows, or None if every endpoint fails. Each is tried
    three times, waiting at least 30s after an error or a rate limit."""
    for endpoint in SPARQL_ENDPOINTS:
        for attempt in range(3):
            try:
                r = session.post(
                    endpoint, data={"query": SPARQL}, timeout=300,
                    headers={"Accept": "application/sparql-results+json"})
                if r.status_code == 429:
                    wait = min(max(int(r.headers.get("retry-after", 60)), 30), 120)
                    log(f"{endpoint}: rate limited, waiting {wait}s")
                    time.sleep(wait)
                    continue
                r.raise_for_status()
                rows = r.json()["results"]["bindings"]
                log(f"{endpoint}: {len(rows)} rows")
                return rows
            except (requests.RequestException, ValueError, KeyError) as e:
                log(f"{endpoint}: {e}")
                time.sleep(30)
    return None


def wikidata_items(rows: list[dict]) -> dict[str, dict]:
    """By QID: ja and en labels, kana readings (a set: see kana()),
    coordinates, closed."""
    items: dict[str, dict] = {}
    for row in rows:
        qid = row["item"]["value"].rsplit("/", 1)[-1]
        item = items.setdefault(
            qid, {"coords": set(), "kana": set(), "closed": False})
        for key in ("ja", "en"):
            if key in row:
                item.setdefault(key, row[key]["value"])
        if "kana" in row:
            item["kana"].add(row["kana"]["value"])
        m = re.search(r"Point\(\s*([-\d.]+)\s+([-\d.]+)\s*\)",
                      row["coord"]["value"], re.I)
        if m:
            item["coords"].add((float(m[1]), float(m[2])))
        if "closed" in row:
            item["closed"] = True
    return items


PARENS = re.compile(r"\s*[（(][^）)]*[）)]\s*$")
JA_SUFFIX = re.compile(r"(駅|停留場|停留所|電停)$")
VARIANTS = str.maketrans({"ヶ": "ケ", "ヵ": "カ", "祗": "祇"})


def ja_keys(name: str, prefixes: list[str] = ()) -> set[str]:
    """Forms of a Japanese name to match on: as is, without a trailing
    （…） (a sub-name in N02, a disambiguator in Wikidata), without 駅 or
    停留場, and with each of prefixes in front (Wikidata names some
    stations shared by two companies 阪急電鉄西院駅 and 京福電気鉄道西院駅).
    ヶ and ケ are the same."""
    name = unicodedata.normalize("NFKC", name).translate(VARIANTS)
    keys = {name, PARENS.sub("", name)}
    keys |= {JA_SUFFIX.sub("", k) for k in keys}
    keys |= {p + k for p in prefixes for k in keys}
    return {k for k in keys if k}


def km(a: tuple[float, float], b: tuple[float, float]) -> float:
    dx = (a[0] - b[0]) * math.cos(math.radians((a[1] + b[1]) / 2))
    return math.hypot(dx, a[1] - b[1]) * 111.2


def romaji(en: str) -> str:
    """'Ōmiya Station (Saitama)' → 'Ōmiya'."""
    en = PARENS.sub("", en)
    return re.sub(r"\s+(Station|Stop|Tram Stop|Streetcar Stop)$", "", en,
                  flags=re.I)


ASCII_PUNCTUATION = str.maketrans(
    {"‐": "-", "‑": "-", "–": "-", "—": "-", "・": "-", "·": "-", "･": "-",
     "’": "'", "‘": "'"})


def ascii_romaji(text: str) -> str:
    """'Ōmiya' → 'Omiya', 'Zushi·Hayama' → 'Zushi-Hayama'."""
    text = unicodedata.normalize("NFKD", text.translate(ASCII_PUNCTUATION))
    return unicodedata.normalize(
        "NFKC", "".join(c for c in text if not unicodedata.combining(c)))


def historical_kana(k: str) -> int:
    """Signs of the historical spelling: ゐ, ゑ, を, and は-row kana
    after the first (ふくをかくうかう for ふくおかくうこう)."""
    return sum(c in "ゐゑを" for c in k) + sum(c in "はひふへほ" for c in k[1:])


def kana(item: dict) -> str | None:
    """Reading in kana, less the えき of 駅 or the reading of 停留場. A few
    items have the historical spelling as well as the modern one: take
    the more modern, so the choice doesn't depend on the query's order."""
    readings, ja = item.get("kana"), item.get("ja", "")
    if not readings:
        return None
    k = min(readings, key=lambda k: (historical_kana(k), k))
    if ja.endswith("駅"):
        k = re.sub(r"(えき|エキ)$", "", k)
    elif ja.endswith("停留場"):
        k = re.sub(r"(ていりゅうじょう|テイリュウジョウ)$", "", k)
    return k


def match(stations: dict[str, dict], items: dict[str, dict]) -> None:
    """Add Wikidata fields to each station, from the nearest item with
    the same name within MATCH_KM, preferring items not marked closed.
    Failing that, from the nearest open item within NEARBY_KM whose name
    shares a character with the station's: N02 and Wikidata don't always
    name a station alike (鷹巣 and 鷹ノ巣駅, 京成幕張本郷 and 幕張本郷駅)."""
    by_key: dict[str, list[str]] = defaultdict(list)
    for qid, item in items.items():
        if "ja" in item and item["coords"]:
            for key in ja_keys(item["ja"]):
                by_key[key].append(qid)

    for s in stations.values():
        here = (s["lng"], s["lat"])
        candidates = []
        # By the name alone before the company and name: Wikidata has an
        # item for Ōmiya station and others for each company's part of it.
        plain = ja_keys(s["name"])
        for key in ja_keys(s["name"], s["companies"]):
            for qid in by_key.get(key, []):
                item = items[qid]
                d = min(km(here, c) for c in item["coords"])
                if d <= MATCH_KM:
                    candidates.append(
                        (item["closed"], key not in plain, d, qid))
        if not candidates:
            for qid, item in items.items():
                if item["closed"] or "ja" not in item or not item["coords"]:
                    continue
                if set(JA_SUFFIX.sub("", item["ja"])) & set(s["name"]):
                    d = min(km(here, c) for c in item["coords"])
                    if d <= NEARBY_KM:
                        candidates.append((False, True, d, qid))
        qid = min(candidates)[-1] if candidates else None
        item = items[qid] if qid else {}
        name = romaji(item["en"]) if "en" in item else None
        s.update({
            "name_kana": kana(item),
            "name_romaji": name,
            "name_ascii": ascii_romaji(name) if name else None,
            "wikidata": qid,
        })


WIKIDATA_FIELDS = ("name_kana", "name_romaji", "name_ascii", "wikidata")


def keep_previous(stations: dict[str, dict], previous: Path) -> None:
    """Wikidata fields from the previous harvest, when Wikidata is down."""
    old = {}
    if previous.exists():
        old = {s["station_id"]: s for s in json.loads(previous.read_text())}
    for sid, s in stations.items():
        for field in WIKIDATA_FIELDS:
            s[field] = old.get(sid, {}).get(field)


# --- Output ----------------------------------------------------------------

FIELD_ORDER = [
    "station_id", "name", "name_kana", "name_romaji", "name_ascii",
    "lat", "lng", "companies", "lines", "operator_types", "railway_types",
    "wikidata",
]


def metadata(edition: str, table: str) -> dict:
    page = N02_PAGE.format(yy=edition)
    return {
        "title": "Railway stations in Japan",
        "description_html": (
            f"Every railway station in Japan, from MLIT's "
            f"<a href=\"{page}\">国土数値情報（鉄道データ）</a> N02-{edition} "
            f"(as of 31 December 20{edition}), with romaji and "
            f"kana from <a href=\"https://www.wikidata.org/\">Wikidata</a>."
        ),
        "license": "CC BY 4.0",
        "license_url": "https://creativecommons.org/licenses/by/4.0/deed.ja",
        "source": f"「国土数値情報（鉄道データ）」（国土交通省）N02-{edition} を加工して作成; Wikidata (CC0)",
        "source_url": page,
        "databases": {
            "data": {
                "tables": {
                    table: {
                        "sort": "station_id",
                        "label_column": "name",
                    }
                }
            }
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--output", type=Path,
                        default=Path(f"stations-{date.today().isoformat()}.json"))
    parser.add_argument("--previous", type=Path, default=Path("stations.json"),
                        help="last harvest, for Wikidata fields if it's down")
    parser.add_argument("--metadata", type=Path, default=Path("metadata.json"))
    parser.add_argument("--n02", help="N02 zip (path or URL) instead of the newest")
    parser.add_argument("--no-wikidata", action="store_true",
                        help="don't query Wikidata; keep the previous fields")
    args = parser.parse_args()

    source = args.n02 or find_n02()[1]
    edition, features = read_n02(source)
    stations = group_stations(features)
    log(f"N02-{edition}: {len(features)} rows, {len(stations)} stations")
    if len(stations) < MIN_STATIONS:
        raise SystemExit(f"Only {len(stations)} stations (< {MIN_STATIONS})")

    rows = None if args.no_wikidata else query_wikidata()
    if rows is None:
        if not args.previous.exists():
            raise SystemExit(f"Wikidata unavailable and no {args.previous}")
        log(f"Wikidata unavailable: keeping romaji from {args.previous}")
        keep_previous(stations, args.previous)
    else:
        match(stations, wikidata_items(rows))
        matched = sum(1 for s in stations.values() if s["wikidata"])
        log(f"Matched {matched} of {len(stations)} stations to Wikidata")
        if matched < MIN_MATCHED * len(stations):
            raise SystemExit(f"Only {matched} stations matched Wikidata")

    result = [{f: s[f] for f in FIELD_ORDER}
              for _, s in sorted(stations.items())]
    args.output.write_text(
        json.dumps(result, ensure_ascii=False, indent=2) + "\n")
    args.metadata.write_text(
        json.dumps(metadata(edition, "stations"), ensure_ascii=False, indent=2)
        + "\n")
    log(f"Wrote {len(result)} stations to {args.output}")


if __name__ == "__main__":
    main()
