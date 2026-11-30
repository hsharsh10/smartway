"""Streaming, dry-run-first importer for the DMRC static GTFS feed.

This module is intentionally not called from application startup. A caller must
explicitly opt into committing an import after reviewing its validation summary.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
import csv
import hashlib
import json
from pathlib import Path
from typing import Dict, Iterable, Iterator, List, Set

from sqlalchemy.orm import Session

from backend.app.models.models import (
    DmrcDatasetImport,
    DmrcRoute,
    DmrcServiceCalendar,
    DmrcShapePoint,
    DmrcStop,
    DmrcStopTime,
    DmrcTrip,
)


REQUIRED_COLUMNS = {
    "agency.txt": {"agency_id", "agency_name", "agency_timezone"},
    "calendar.txt": {
        "service_id", "monday", "tuesday", "wednesday", "thursday",
        "friday", "saturday", "sunday", "start_date", "end_date",
    },
    "routes.txt": {"route_id", "route_type"},
    "stops.txt": {"stop_id", "stop_name", "stop_lat", "stop_lon"},
    "stop_times.txt": {"trip_id", "arrival_time", "departure_time", "stop_id", "stop_sequence"},
    "trips.txt": {"route_id", "service_id", "trip_id"},
    "shapes.txt": {"shape_id", "shape_pt_lat", "shape_pt_lon", "shape_pt_sequence"},
}

FILE_ORDER = tuple(REQUIRED_COLUMNS)
BATCH_SIZE = 250


@dataclass
class ImportSummary:
    dataset_path: str
    checksum_sha256: str
    version: str
    calendar_status: str
    counts: Dict[str, int] = field(default_factory=dict)
    errors: List[str] = field(default_factory=list)
    committed: bool = False

    @property
    def valid(self) -> bool:
        return not self.errors


def _read_rows(path: Path, filename: str) -> Iterator[dict]:
    with (path / filename).open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        actual = set(reader.fieldnames or ())
        missing = REQUIRED_COLUMNS[filename] - actual
        if missing:
            raise ValueError(f"{filename}: missing required columns: {sorted(missing)}")
        yield from reader


def _checksum(path: Path) -> str:
    digest = hashlib.sha256()
    for filename in FILE_ORDER:
        file_path = path / filename
        digest.update(filename.encode("utf-8"))
        with file_path.open("rb") as handle:
            while chunk := handle.read(1024 * 1024):
                digest.update(chunk)
    return digest.hexdigest()


def _float_in_range(raw: str, low: float, high: float) -> bool:
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return False
    return value == value and abs(value) != float("inf") and low <= value <= high


def _int_value(raw: str, field_name: str) -> int:
    try:
        return int(raw)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"invalid integer in {field_name}") from exc


def _parse_date(raw: str, field_name: str) -> date:
    try:
        return datetime.strptime(raw, "%Y%m%d").date()
    except (TypeError, ValueError) as exc:
        raise ValueError(f"invalid date in {field_name}") from exc


def validate_dmrc_dataset(dataset_path: Path, *, today: date | None = None) -> ImportSummary:
    """Validate the feed using streaming passes and bounded identifier sets."""
    path = Path(dataset_path).resolve()
    summary = ImportSummary(str(path), "", "", "UNKNOWN")
    if not path.is_dir():
        summary.errors.append("dataset directory does not exist")
        return summary
    missing_files = [name for name in FILE_ORDER if not (path / name).is_file()]
    if missing_files:
        summary.errors.append(f"missing GTFS files: {missing_files}")
        return summary
    try:
        summary.checksum_sha256 = _checksum(path)
        summary.version = summary.checksum_sha256[:16]

        ids: Dict[str, Set[str]] = {}
        for filename, key in (("agency.txt", "agency_id"), ("calendar.txt", "service_id"),
                              ("routes.txt", "route_id"), ("stops.txt", "stop_id"),
                              ("trips.txt", "trip_id")):
            seen: Set[str] = set()
            count = 0
            for row in _read_rows(path, filename):
                count += 1
                value = (row.get(key) or "").strip()
                if not value:
                    summary.errors.append(f"{filename}: blank {key} at row {count + 1}")
                elif value in seen:
                    summary.errors.append(f"{filename}: duplicate {key} {value}")
                seen.add(value)
            ids[filename] = seen
            summary.counts[filename] = count

        calendar_dates: List[date] = []
        for row_number, row in enumerate(_read_rows(path, "calendar.txt"), start=2):
            try:
                start = _parse_date(row["start_date"], "start_date")
                end = _parse_date(row["end_date"], "end_date")
                if end < start:
                    summary.errors.append(f"calendar.txt: end_date precedes start_date at row {row_number}")
                calendar_dates.append(end)
                for day in ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"):
                    if row.get(day) not in {"0", "1"}:
                        summary.errors.append(f"calendar.txt: invalid {day} at row {row_number}")
            except ValueError as exc:
                summary.errors.append(f"calendar.txt: {exc} at row {row_number}")
        today = today or date.today()
        summary.calendar_status = "EXPIRED" if calendar_dates and max(calendar_dates) < today else "CURRENT"

        for row_number, row in enumerate(_read_rows(path, "stops.txt"), start=2):
            if not _float_in_range(row.get("stop_lat"), -90, 90) or not _float_in_range(row.get("stop_lon"), -180, 180):
                summary.errors.append(f"stops.txt: invalid coordinates at row {row_number}")

        shape_ids: Set[str] = set()
        for row_number, row in enumerate(_read_rows(path, "shapes.txt"), start=2):
            shape_id = row.get("shape_id", "").strip()
            if not shape_id:
                summary.errors.append(f"shapes.txt: blank shape_id at row {row_number}")
            elif shape_id in shape_ids:
                # Repeated shape_id values are expected because a shape has points.
                pass
            shape_ids.add(shape_id)

        route_ids, service_ids, shape_ids, trip_ids, stop_ids = (
            ids["routes.txt"], ids["calendar.txt"], shape_ids, ids["trips.txt"], ids["stops.txt"]
        )
        for row_number, row in enumerate(_read_rows(path, "trips.txt"), start=2):
            if row.get("route_id", "").strip() not in route_ids:
                summary.errors.append(f"trips.txt: unknown route_id at row {row_number}")
            if row.get("service_id", "").strip() not in service_ids:
                summary.errors.append(f"trips.txt: unknown service_id at row {row_number}")
            shape_id = (row.get("shape_id") or "").strip()
            if shape_id and shape_id not in shape_ids:
                summary.errors.append(f"trips.txt: unknown shape_id at row {row_number}")

        previous_sequence: Dict[str, int] = {}
        for row_number, row in enumerate(_read_rows(path, "stop_times.txt"), start=2):
            trip_id = row.get("trip_id", "").strip()
            if trip_id not in trip_ids or row.get("stop_id", "").strip() not in stop_ids:
                summary.errors.append(f"stop_times.txt: broken reference at row {row_number}")
            try:
                sequence = _int_value(row.get("stop_sequence"), "stop_sequence")
                if sequence < 0 or (trip_id in previous_sequence and sequence <= previous_sequence[trip_id]):
                    summary.errors.append(f"stop_times.txt: invalid sequence at row {row_number}")
                previous_sequence[trip_id] = sequence
            except ValueError as exc:
                summary.errors.append(f"stop_times.txt: {exc} at row {row_number}")

        previous_shape_sequence: Dict[str, int] = {}
        for row_number, row in enumerate(_read_rows(path, "shapes.txt"), start=2):
            shape_id = row.get("shape_id", "").strip()
            if not _float_in_range(row.get("shape_pt_lat"), -90, 90) or not _float_in_range(row.get("shape_pt_lon"), -180, 180):
                summary.errors.append(f"shapes.txt: invalid coordinates at row {row_number}")
            try:
                sequence = _int_value(row.get("shape_pt_sequence"), "shape_pt_sequence")
                if sequence < 0 or (shape_id in previous_shape_sequence and sequence <= previous_shape_sequence[shape_id]):
                    summary.errors.append(f"shapes.txt: invalid sequence at row {row_number}")
                previous_shape_sequence[shape_id] = sequence
            except ValueError as exc:
                summary.errors.append(f"shapes.txt: {exc} at row {row_number}")

        summary.counts["shapes.txt"] = sum(1 for _ in _read_rows(path, "shapes.txt"))
        summary.counts["stop_times.txt"] = sum(1 for _ in _read_rows(path, "stop_times.txt"))
    except (OSError, csv.Error, ValueError) as exc:
        summary.errors.append(str(exc))
    return summary


def import_dmrc_dataset(
    session: Session,
    dataset_path: Path,
    *,
    commit: bool = False,
    today: date | None = None,
) -> ImportSummary:
    """Validate and optionally import a dataset. ``commit`` defaults to False."""
    summary = validate_dmrc_dataset(dataset_path, today=today)
    if not summary.valid or not commit:
        return summary

    existing = session.query(DmrcDatasetImport).filter(
        DmrcDatasetImport.dataset_key == "DMRC",
        DmrcDatasetImport.checksum_sha256 == summary.checksum_sha256,
        DmrcDatasetImport.status.in_(["IMPORTED", "ACTIVE"]),
    ).first()
    if existing:
        summary.committed = True
        return summary

    metadata = DmrcDatasetImport(
        dataset_key="DMRC", version=summary.version, source_path=summary.dataset_path,
        checksum_sha256=summary.checksum_sha256, status="IMPORTED",
        calendar_status=summary.calendar_status,
        record_counts=json.dumps(summary.counts, sort_keys=True),
    )
    try:
        with session.begin_nested():
            session.add(metadata)
            session.flush()
            dataset_id = metadata.id
            _insert_rows(session, Path(dataset_path), dataset_id)
        session.commit()
    except Exception:
        session.rollback()
        raise
    summary.committed = True
    return summary


def _insert_rows(session: Session, path: Path, dataset_id: int) -> None:
    def add_batched(items: Iterable[object]) -> None:
        batch: List[object] = []
        for item in items:
            batch.append(item)
            if len(batch) >= BATCH_SIZE:
                session.add_all(batch)
                session.flush()
                session.expunge_all()
                batch.clear()
        if batch:
            session.add_all(batch)
            session.flush()
            session.expunge_all()

    add_batched(
        DmrcStop(dataset_id=dataset_id, stop_id=row["stop_id"], stop_code=row.get("stop_code"),
                 name=row["stop_name"], latitude=float(row["stop_lat"]), longitude=float(row["stop_lon"]),
                 parent_station=row.get("parent_station"), location_type=int(row["location_type"]) if row.get("location_type") else None)
        for row in _read_rows(path, "stops.txt")
    )
    add_batched(
        DmrcRoute(dataset_id=dataset_id, route_id=row["route_id"], agency_id=row.get("agency_id"),
                  short_name=row.get("route_short_name"), long_name=row.get("route_long_name"),
                  route_type=int(row["route_type"]) if row.get("route_type") else None)
        for row in _read_rows(path, "routes.txt")
    )
    add_batched(
        DmrcServiceCalendar(dataset_id=dataset_id, service_id=row["service_id"],
                            **{day: row[day] == "1" for day in ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")},
                            start_date=row["start_date"], end_date=row["end_date"])
        for row in _read_rows(path, "calendar.txt")
    )
    add_batched(
        DmrcTrip(dataset_id=dataset_id, trip_id=row["trip_id"], route_id=row["route_id"],
                 service_id=row["service_id"], shape_id=row.get("shape_id"),
                 direction_id=int(row["direction_id"]) if row.get("direction_id") else None,
                 headsign=row.get("trip_headsign"))
        for row in _read_rows(path, "trips.txt")
    )
    add_batched(
        DmrcStopTime(dataset_id=dataset_id, trip_id=row["trip_id"], stop_id=row["stop_id"],
                     stop_sequence=int(row["stop_sequence"]), arrival_time=row.get("arrival_time"),
                     departure_time=row.get("departure_time"),
                     shape_dist_traveled=float(row["shape_dist_traveled"]) if row.get("shape_dist_traveled") else None)
        for row in _read_rows(path, "stop_times.txt")
    )
    add_batched(
        DmrcShapePoint(dataset_id=dataset_id, shape_id=row["shape_id"],
                       latitude=float(row["shape_pt_lat"]), longitude=float(row["shape_pt_lon"]),
                       shape_sequence=int(row["shape_pt_sequence"]),
                       shape_dist_traveled=float(row["shape_dist_traveled"]) if row.get("shape_dist_traveled") else None)
        for row in _read_rows(path, "shapes.txt")
    )
