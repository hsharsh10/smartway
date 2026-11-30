"""Load the local DTC feed and deduplicate identical ordered trip patterns."""

import csv
from array import array
from collections import defaultdict
from dataclasses import dataclass, field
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
    route_meta: dict[str, tuple[str, str, str]] = field(default_factory=dict)
    route_shapes: dict[str, str] = field(default_factory=dict)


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

    routes = {}
    route_meta: dict[str, tuple[str, str, str]] = {}
    for row in _rows(directory / "routes.txt"):
        short_name = (row.get("route_short_name") or row.get("route_long_name") or row["route_id"]).strip()
        routes[row["route_id"]] = short_name
        route_meta[short_name] = (
            (row.get("agency_id") or "").strip(),
            (row.get("route_long_name") or "").strip(),
            (row.get("route_desc") or "").strip(),
        )

    trips = {}
    trip_shapes: dict[str, str] = {}
    for row in _rows(directory / "trips.txt"):
        rid = row["route_id"]
        if rid in routes:
            tid = row["trip_id"]
            trips[tid] = routes[rid]
            sid = (row.get("shape_id") or "").strip()
            if sid:
                trip_shapes[tid] = sid

    # Keep sequence and stop index in a compact array per trip, using fast positional csv.reader.
    trip_stops = defaultdict(lambda: array("I"))
    invalid_trips = set()
    with (directory / "stop_times.txt").open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.reader(stream)
        header = next(reader, [])
        col_idx = {name: i for i, name in enumerate(header)}
        i_trip = col_idx["trip_id"]
        i_stop = col_idx["stop_id"]
        i_seq = col_idx["stop_sequence"]
        for row in reader:
            trip_id = row[i_trip]
            if trip_id not in trips:
                continue
            stop_id = stop_ids.get(row[i_stop])
            sequence = int(row[i_seq])
            if stop_id is None or sequence < 0:
                invalid_trips.add(trip_id)
                continue
            trip_stops[trip_id].extend((sequence, stop_id))

    patterns = set()
    route_best_len: dict[str, int] = {}
    route_shapes: dict[str, str] = {}
    for trip_id, positions in trip_stops.items():
        if trip_id in invalid_trips or len(positions) < 4:
            continue
        ordered = sorted(zip(positions[::2], positions[1::2]))
        if any(first[0] == second[0] for first, second in zip(ordered, ordered[1:])):
            continue
        route_no = trips[trip_id]
        patterns.add((route_no, tuple(stop_id for _, stop_id in ordered)))
        if trip_id in trip_shapes and len(ordered) > route_best_len.get(route_no, 0):
            route_best_len[route_no] = len(ordered)
            route_shapes[route_no] = trip_shapes[trip_id]

    return DtcFeed(stops, patterns, route_meta=route_meta, route_shapes=route_shapes)


@lru_cache(maxsize=1)
def _load_all_shapes(directory=DTC_DIR) -> dict[str, list[list[float]]]:
    shapes_path = Path(directory) / "shapes.txt"
    if not shapes_path.exists():
        return {}
    raw: dict[str, list[tuple[int, float, float]]] = defaultdict(list)
    with shapes_path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.reader(stream)
        header = next(reader, [])
        col_idx = {name: i for i, name in enumerate(header)}
        i_id = col_idx["shape_id"]
        i_lat = col_idx["shape_pt_lat"]
        i_lon = col_idx["shape_pt_lon"]
        i_seq = col_idx["shape_pt_sequence"]
        for row in reader:
            raw[row[i_id]].append((int(row[i_seq]), float(row[i_lat]), float(row[i_lon])))
    result: dict[str, list[list[float]]] = {}
    for sid, pts in raw.items():
        pts.sort(key=lambda x: x[0])
        result[sid] = [[round(lat, 6), round(lon, 6)] for _, lat, lon in pts]
    return result


def load_shape_coords(shape_id: str, directory=DTC_DIR) -> list[list[float]]:
    if not shape_id:
        return []
    return _load_all_shapes(directory).get(shape_id, [])
