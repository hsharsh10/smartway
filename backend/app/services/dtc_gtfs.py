"""Load the local DTC feed and deduplicate identical ordered trip patterns."""

import csv
from array import array
from collections import defaultdict
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path


DTC_DIR = Path(__file__).resolve().parents[2] / "data" / "raw" / "dtc"


@dataclass(frozen=True)
class DtcStop:
    name: str
    latitude: float
    longitude: float


@dataclass
class DtcFeed:
    stops: dict[int, DtcStop]
    patterns: set[tuple[str, tuple[int, ...]]]


def _rows(path):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        yield from csv.DictReader(stream)


@lru_cache(maxsize=1)
def load_dtc_feed(directory=DTC_DIR):
    try:
        return _read_feed(directory)
    except FileNotFoundError:
        return None


def _read_feed(directory):
    stop_ids = {}
    stops = {}
    for row in _rows(directory / "stops.txt"):
        stop_id = len(stop_ids)
        stop_ids[row["stop_id"]] = stop_id
        stops[stop_id] = DtcStop(row["stop_name"], float(row["stop_lat"]), float(row["stop_lon"]))

    routes = {
        row["route_id"]: row["route_short_name"] or row["route_long_name"] or row["route_id"]
        for row in _rows(directory / "routes.txt")
    }
    trips = {
        row["trip_id"]: routes[row["route_id"]]
        for row in _rows(directory / "trips.txt") if row["route_id"] in routes
    }
    # Keep sequence and stop index in a compact array per trip, even if rows are interleaved.
    trip_stops = defaultdict(lambda: array("I"))
    invalid_trips = set()
    for row in _rows(directory / "stop_times.txt"):
        trip_id = row["trip_id"]
        if trip_id not in trips:
            continue
        stop_id = stop_ids.get(row["stop_id"])
        sequence = int(row["stop_sequence"])
        if stop_id is None or sequence < 0:
            invalid_trips.add(trip_id)
            continue
        trip_stops[trip_id].extend((sequence, stop_id))

    patterns = set()
    for trip_id, positions in trip_stops.items():
        if trip_id in invalid_trips or len(positions) < 4:
            continue
        ordered = sorted(zip(positions[::2], positions[1::2]))
        if any(first[0] == second[0] for first, second in zip(ordered, ordered[1:])):
            continue
        patterns.add((trips[trip_id], tuple(stop_id for _, stop_id in ordered)))
    return DtcFeed(stops, patterns)
