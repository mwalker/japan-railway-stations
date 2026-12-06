# /// script
# requires-python = ">=3.13"
# dependencies = [
#     "csv-diff",
# ]
# ///

"""
Commit message for a new harvest: stations opened, closed, renamed, moved
and given new romaji at the top, then csv-diff's full list of changes.

Usage:
    uv run scripts/generate-commit-message.py [--date YYYY-MM-DD]

Compares stations.json (the last harvest) with stations-YYYY-MM-DD.json
(default: today's), and names the N02 edition from metadata.json.
"""

import argparse
import json
import math
from datetime import date, datetime, timezone
from pathlib import Path

import csv_diff

KEY = "station_id"
MOVED_KM = 0.1


def load(path: Path) -> dict[str, dict]:
    with path.open() as f:
        return {station[KEY]: station for station in json.load(f)}


def flatten(stations: dict[str, dict]) -> dict[str, dict]:
    """Lists as JSON text, for csv-diff. (Its own load_json escapes
    non-ASCII, which makes Japanese unreadable in the diff.)"""
    return {
        key: {
            field: json.dumps(value, ensure_ascii=False)
            if isinstance(value, (list, dict)) else value
            for field, value in station.items()
        }
        for key, station in stations.items()
    }


def describe(s: dict) -> str:
    """'003700: 新宿 Shinjuku (京王電鉄, 小田急電鉄, …)'"""
    romaji = f" {s['name_romaji']}" if s.get("name_romaji") else ""
    return f"{s[KEY]}: {s['name']}{romaji} ({', '.join(s['companies'])})"


def km(a: dict, b: dict) -> float:
    dx = (a["lng"] - b["lng"]) * math.cos(math.radians(a["lat"]))
    return math.hypot(dx, a["lat"] - b["lat"]) * 111.2


def section(title: str, lines: list[str]) -> list[str]:
    return [f"## {title}", "", *lines, ""] if lines else []


def edition(metadata: Path) -> str:
    try:
        return json.loads(metadata.read_text())["source"].split("）")[-1].split()[0]
    except (OSError, ValueError, KeyError, IndexError):
        return ""


def generate(old_file: Path, new_file: Path, metadata: Path,
             when: datetime | None = None) -> str:
    when = when or datetime.now(timezone.utc)
    timestamp = when.strftime("%a %b %d %H:%M:%S UTC %Y")
    new = load(new_file)
    source = edition(metadata)
    source = f" from {source}" if source else ""

    if not old_file.exists():
        return f"{timestamp}\n\nFirst harvest: {len(new)} stations{source}"

    old = load(old_file)
    added = [new[k] for k in sorted(new.keys() - old.keys())]
    removed = [old[k] for k in sorted(old.keys() - new.keys())]
    both = sorted(old.keys() & new.keys())

    renamed = [
        f"{k}: {old[k]['name']} → {new[k]['name']}"
        for k in both if old[k]["name"] != new[k]["name"]
    ]
    moved = [
        f"{k}: {new[k]['name']}: {km(old[k], new[k]) * 1000:.0f} m"
        for k in both if km(old[k], new[k]) > MOVED_KM
    ]
    romaji = [
        f"{k}: {new[k]['name']}: {old[k]['name_romaji']} → {new[k]['name_romaji']}"
        for k in both if old[k]["name_romaji"] != new[k]["name_romaji"]
    ]

    detail = csv_diff.human_text(
        csv_diff.compare(flatten(old), flatten(new)), key=KEY
    ).strip()

    parts = [
        timestamp,
        "",
        f"{len(new)} stations ({len(new) - len(old):+d}){source}",
        "",
        *section("New stations", [describe(s) for s in added]),
        *section("Closed stations", [describe(s) for s in removed]),
        *section("Renamed", renamed),
        *section("Moved", moved),
        *section("Romaji", romaji),
        "## Detailed Changes",
        "",
        detail or "no changes",
    ]
    return "\n".join(parts).rstrip()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--date", default=date.today().isoformat(),
                        help="date of the new harvest file (default: today)")
    args = parser.parse_args()
    try:
        print(generate(Path("stations.json"),
                       Path(f"stations-{args.date}.json"),
                       Path("metadata.json")))
    except BrokenPipeError:
        pass
