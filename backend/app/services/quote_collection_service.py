"""Private, local CSV collection validation and import for the pilot.

This module deliberately imports no pricing or ML services. It can therefore be
used before application-wide model initialization and never touches the live
database during validation-only operations.
"""

from __future__ import annotations

import csv
import hashlib
import json
import math
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Optional

from sqlalchemy.orm import Session

from backend.app.models.models import FareObservation, ProviderVehicleCategory
from backend.app.provenance import FareClassification, FareType, MeasurementSource, ObservationSource, VerificationStatus, normalize_utc_naive
from backend.app.temporal import delhi_temporal_features


PICKUP_TOLERANCE_M = 100.0
DROP_TOLERANCE_M = 100.0
CAPTURE_TOLERANCE_SECONDS = 120.0
IDENTIFIER_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,99}$")
SHA256_RE = re.compile(r"^[0-9a-fA-F]{64}$")
CSV_FIELDS = (
    "provider_code", "provider_product_name", "category_code", "pickup_lat", "pickup_lon",
    "drop_lat", "drop_lon", "distance_km", "duration_min", "provider_distance_km",
    "provider_duration_min", "distance_source", "duration_source", "fare_type",
    "quoted_fare", "fare_min", "fare_max", "currency", "quote_captured_at",
    "quote_expires_at", "collector_id", "collection_session_id", "provider_quote_id",
    "evidence_uri", "evidence_sha256", "discount_amount", "surge_multiplier",
    "surge_displayed", "notes",
)


def _text(row: dict[str, str], key: str) -> str:
    return (row.get(key) or "").strip()


def _float(value: str, field: str, *, positive: bool = False, nonnegative: bool = False) -> float:
    if not value:
        raise ValueError(f"{field} is required")
    try:
        result = float(value)
    except (TypeError, ValueError):
        raise ValueError(f"{field} must be numeric")
    if not math.isfinite(result):
        raise ValueError(f"{field} must be finite")
    if positive and result <= 0:
        raise ValueError(f"{field} must be positive")
    if nonnegative and result < 0:
        raise ValueError(f"{field} must be nonnegative")
    return result


def _optional_float(row: dict[str, str], field: str, **kwargs) -> Optional[float]:
    value = _text(row, field)
    return None if not value else _float(value, field, **kwargs)


def _timestamp(value: str, field: str, *, required: bool) -> Optional[datetime]:
    if not value:
        if required:
            raise ValueError(f"{field} is required")
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        raise ValueError(f"{field} must be ISO-8601")
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError(f"{field} must include an explicit timezone")
    return normalize_utc_naive(parsed)


def _bool(value: str, field: str) -> Optional[bool]:
    if not value:
        return None
    normalized = value.lower()
    if normalized in {"true", "1", "yes"}:
        return True
    if normalized in {"false", "0", "no"}:
        return False
    raise ValueError(f"{field} must be true or false")


def _valid_coordinates(lat: float, lon: float, prefix: str) -> None:
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        raise ValueError(f"{prefix} coordinates are outside valid bounds")


def _distance_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    from math import asin, cos, radians, sin, sqrt
    dlat, dlon = radians(lat2 - lat1), radians(lon2 - lon1)
    a = sin(dlat / 2) ** 2 + cos(radians(lat1)) * cos(radians(lat2)) * sin(dlon / 2) ** 2
    return 2 * 6371000 * asin(sqrt(min(1.0, max(0.0, a))))


def _canonical(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


@dataclass
class ValidatedQuote:
    row_number: int
    values: dict[str, Any]
    duplicate_fingerprint: str
    evidence_path: Optional[Path]
    exact_duplicate: Optional[int] = None
    probable_duplicate: Optional[int] = None


class QuoteCollectionService:
    def __init__(self, evidence_root: Path):
        self.evidence_root = evidence_root.resolve()

    def _evidence(self, raw: str, supplied_hash: str) -> tuple[Path, str]:
        if not raw:
            raise ValueError("evidence_uri is required")
        if "://" in raw:
            raise ValueError("external evidence URLs are not accepted")
        candidate = Path(raw)
        if not candidate.is_absolute():
            candidate = self.evidence_root / candidate
        if candidate.is_symlink():
            raise ValueError("evidence_uri must not be a symbolic link")
        resolved = candidate.resolve(strict=False)
        try:
            resolved.relative_to(self.evidence_root)
        except ValueError:
            raise ValueError("evidence_uri escapes the approved private evidence directory")
        if resolved.is_symlink():
            raise ValueError("symbolic-link evidence targets are not accepted")
        if not resolved.is_file():
            raise ValueError("evidence file does not exist")
        digest = hashlib.sha256(resolved.read_bytes()).hexdigest()
        if supplied_hash and not SHA256_RE.fullmatch(supplied_hash):
            raise ValueError("evidence_sha256 must be a 64-character hexadecimal hash")
        if supplied_hash and supplied_hash.lower() != digest:
            raise ValueError("evidence_sha256 does not match the evidence file")
        return resolved, digest

    def _fingerprint(self, values: dict[str, Any]) -> str:
        identity = {
            "provider_code": values["provider_code"],
            "category_code": values["category_code"],
            "pickup": [round(values["pickup_lat"], 6), round(values["pickup_lon"], 6)],
            "drop": [round(values["drop_lat"], 6), round(values["drop_lon"], 6)],
            "captured": values["quote_captured_at"].isoformat(),
            "quoted_fare": values["quoted_fare"],
            "fare_min": values["fare_min"],
            "fare_max": values["fare_max"],
        }
        # A missing provider quote ID is not converted into a shared sentinel ID.
        if values.get("provider_quote_id"):
            identity["provider_quote_id"] = values["provider_quote_id"]
        return hashlib.sha256(_canonical(identity).encode("utf-8")).hexdigest()

    def validate_row(self, row: dict[str, str], row_number: int, db: Optional[Session] = None) -> ValidatedQuote:
        provider = _text(row, "provider_code")
        category = _text(row, "category_code")
        product = _text(row, "provider_product_name")
        if not provider or not category or not product:
            raise ValueError("provider_code, category_code and provider_product_name are required")
        if db is not None and db.query(ProviderVehicleCategory).filter(
            ProviderVehicleCategory.provider_code == provider,
            ProviderVehicleCategory.category_code == category,
        ).first() is None:
            raise ValueError("unknown provider/category combination")

        pickup_lat = _float(_text(row, "pickup_lat"), "pickup_lat")
        pickup_lon = _float(_text(row, "pickup_lon"), "pickup_lon")
        drop_lat = _float(_text(row, "drop_lat"), "drop_lat")
        drop_lon = _float(_text(row, "drop_lon"), "drop_lon")
        _valid_coordinates(pickup_lat, pickup_lon, "pickup")
        _valid_coordinates(drop_lat, drop_lon, "drop")
        distance = _float(_text(row, "distance_km"), "distance_km", positive=True)
        duration = _float(_text(row, "duration_min"), "duration_min", positive=True)
        provider_distance = _optional_float(row, "provider_distance_km", positive=True)
        provider_duration = _optional_float(row, "provider_duration_min", positive=True)

        distance_source = _text(row, "distance_source") or None
        duration_source = _text(row, "duration_source") or None
        allowed_sources = {item.value for item in MeasurementSource}
        if distance_source and distance_source not in allowed_sources:
            raise ValueError("invalid distance_source")
        if duration_source and duration_source not in allowed_sources:
            raise ValueError("invalid duration_source")
        if distance_source == MeasurementSource.PROVIDER.value and provider_distance is None:
            raise ValueError("provider_distance_km is required when distance_source is PROVIDER")
        if duration_source == MeasurementSource.PROVIDER.value and provider_duration is None:
            raise ValueError("provider_duration_min is required when duration_source is PROVIDER")

        fare_type = _text(row, "fare_type").upper()
        if fare_type not in {item.value for item in FareType}:
            raise ValueError("fare_type must be EXACT or RANGE")
        quoted_fare = _optional_float(row, "quoted_fare", positive=True)
        fare_min = _optional_float(row, "fare_min", positive=True)
        fare_max = _optional_float(row, "fare_max", positive=True)
        if fare_type == FareType.EXACT.value:
            if quoted_fare is None:
                raise ValueError("quoted_fare is required for an exact fare")
            fare_min = quoted_fare if fare_min is None else fare_min
            fare_max = quoted_fare if fare_max is None else fare_max
            if fare_min != quoted_fare or fare_max != quoted_fare:
                raise ValueError("EXACT fare requires fare_min and fare_max to equal quoted_fare")
        else:
            if fare_min is None or fare_max is None:
                raise ValueError("RANGE requires fare_min and fare_max; range-only quotes cannot be stored because quoted_fare is non-null")
            if fare_min > fare_max:
                raise ValueError("fare_min cannot exceed fare_max")
            if quoted_fare is None:
                raise ValueError("RANGE requires quoted_fare because fare_observations.quoted_fare is non-null; no midpoint is inferred")
            if not fare_min <= quoted_fare <= fare_max:
                raise ValueError("quoted_fare must be within fare_min and fare_max")

        currency = _text(row, "currency").upper()
        if currency != "INR":
            raise ValueError("currency must be INR for the pilot")
        captured = _timestamp(_text(row, "quote_captured_at"), "quote_captured_at", required=True)
        expires = _timestamp(_text(row, "quote_expires_at"), "quote_expires_at", required=False)
        now = datetime.now(timezone.utc).replace(tzinfo=None)
        if captured > now:
            raise ValueError("quote_captured_at cannot be in the future")
        if expires is not None and expires < captured:
            raise ValueError("quote_expires_at cannot be earlier than quote_captured_at")

        collector = _text(row, "collector_id")
        session = _text(row, "collection_session_id")
        if not IDENTIFIER_RE.fullmatch(collector or "") or not IDENTIFIER_RE.fullmatch(session or ""):
            raise ValueError("collector_id and collection_session_id must be safe identifiers")
        provider_quote_id = _text(row, "provider_quote_id") or None
        evidence_path, evidence_hash = self._evidence(_text(row, "evidence_uri"), _text(row, "evidence_sha256"))
        discount = _optional_float(row, "discount_amount", nonnegative=True)
        surge = _optional_float(row, "surge_multiplier", positive=True)
        surge_displayed = _bool(_text(row, "surge_displayed"), "surge_displayed")
        notes = _text(row, "notes")
        values = {
            "provider_code": provider, "category_code": category, "provider_product_name": product,
            "pickup_lat": pickup_lat, "pickup_lon": pickup_lon, "drop_lat": drop_lat, "drop_lon": drop_lon,
            "distance_km": distance, "duration_min": duration,
            "provider_distance_km": provider_distance, "provider_duration_min": provider_duration,
            "distance_source": distance_source, "duration_source": duration_source,
            "fare_type": fare_type, "quoted_fare": quoted_fare, "fare_min": fare_min, "fare_max": fare_max,
            "currency": currency, "quote_captured_at": captured, "quote_expires_at": expires,
            "collector_id": collector, "collection_session_id": session, "provider_quote_id": provider_quote_id,
            "evidence_uri": str(evidence_path.relative_to(self.evidence_root)),
            "evidence_sha256": evidence_hash, "discount_amount": discount,
            "surge_multiplier": surge, "surge_displayed": surge_displayed,
            "notes": notes,
        }
        fingerprint = self._fingerprint(values)
        result = ValidatedQuote(row_number, values, fingerprint, evidence_path)
        if db is not None:
            existing = db.query(FareObservation).filter(
                FareObservation.duplicate_fingerprint == fingerprint
            ).first()
            if existing is not None:
                result.exact_duplicate = existing.id
            else:
                result.probable_duplicate = self._probable_duplicate(db, values)
        return result

    def _probable_duplicate(self, db: Session, values: dict[str, Any]) -> Optional[int]:
        rows = db.query(FareObservation).filter(
            FareObservation.provider_code == values["provider_code"],
            FareObservation.category_code == values["category_code"],
        ).all()
        captured = values["quote_captured_at"].replace(tzinfo=timezone.utc)
        for row in rows:
            if row.quote_captured_at is None:
                continue
            row_captured = row.quote_captured_at.replace(tzinfo=timezone.utc)
            if abs((captured - row_captured).total_seconds()) > CAPTURE_TOLERANCE_SECONDS:
                continue
            if abs(float(row.quoted_fare) - float(values["quoted_fare"])) > 0.01:
                continue
            if _distance_m(values["pickup_lat"], values["pickup_lon"], row.pickup_lat, row.pickup_lon) > PICKUP_TOLERANCE_M:
                continue
            if _distance_m(values["drop_lat"], values["drop_lon"], row.drop_lat, row.drop_lon) > DROP_TOLERANCE_M:
                continue
            existing_session = row.collection_session_id
            if existing_session and existing_session != values["collection_session_id"]:
                continue
            return row.id
        return None

    def validate_csv(self, csv_path: Path, db: Optional[Session] = None) -> tuple[list[ValidatedQuote], list[str]]:
        valid: list[ValidatedQuote] = []
        errors: list[str] = []
        seen: dict[str, int] = {}
        with csv_path.open("r", newline="", encoding="utf-8-sig") as handle:
            reader = csv.DictReader(handle)
            missing = [field for field in CSV_FIELDS if field not in (reader.fieldnames or [])]
            if missing:
                return [], [f"header missing fields: {', '.join(missing)}"]
            for row_number, row in enumerate(reader, start=2):
                try:
                    quote = self.validate_row(row, row_number, db)
                    if quote.duplicate_fingerprint in seen:
                        errors.append(f"row {row_number}: exact duplicate of incoming row {seen[quote.duplicate_fingerprint]}")
                        quote.exact_duplicate = seen[quote.duplicate_fingerprint]
                    else:
                        seen[quote.duplicate_fingerprint] = row_number
                    valid.append(quote)
                except ValueError as exc:
                    errors.append(f"row {row_number}: {exc}")
        return valid, errors

    def insert_validated(self, db: Session, quotes: Iterable[ValidatedQuote], allow_probable_duplicates: bool = False) -> tuple[int, list[str]]:
        to_insert: list[FareObservation] = []
        duplicate_messages: list[str] = []
        for quote in quotes:
            if quote.exact_duplicate:
                duplicate_messages.append(f"row {quote.row_number}: exact duplicate; not inserted")
                continue
            if quote.probable_duplicate and not allow_probable_duplicates:
                raise ValueError(
                    f"row {quote.row_number}: probable duplicate of observation {quote.probable_duplicate}; explicit resolution required"
                )
            if quote.probable_duplicate:
                duplicate_messages.append(
                    f"row {quote.row_number}: probable duplicate of observation {quote.probable_duplicate}; explicitly allowed"
                )
            values = quote.values
            captured = values["quote_captured_at"]
            temporal = delhi_temporal_features(captured)
            to_insert.append(FareObservation(
                provider_code=values["provider_code"], category_code=values["category_code"],
                pickup_lat=values["pickup_lat"], pickup_lon=values["pickup_lon"],
                drop_lat=values["drop_lat"], drop_lon=values["drop_lon"],
                distance_km=values["distance_km"], duration_min=values["duration_min"],
                quoted_fare=values["quoted_fare"], fare_min=values["fare_min"], fare_max=values["fare_max"],
                fare_type=values["fare_type"], currency=values["currency"],
                provider_product_name=values["provider_product_name"],
                provider_distance_km=values["provider_distance_km"], provider_duration_min=values["provider_duration_min"],
                distance_source=values["distance_source"], duration_source=values["duration_source"],
                discount_amount=values["discount_amount"], surge_multiplier=values["surge_multiplier"],
                surge_displayed=values["surge_displayed"], source=ObservationSource.MANUAL_COLLECTION.value,
                recorded_at=datetime.utcnow(), quote_captured_at=captured,
                quote_expires_at=values["quote_expires_at"], ingested_at=datetime.utcnow(),
                hour_of_day=temporal["hour_of_day"], day_of_week=temporal["day_of_week"],
                is_weekend=bool(temporal["is_weekend"]),
                is_peak_hour=bool(temporal["is_peak_hour"]),
                collector_id=values["collector_id"], collection_session_id=values["collection_session_id"],
                provider_quote_id=values["provider_quote_id"], evidence_uri=values["evidence_uri"],
                evidence_sha256=values["evidence_sha256"], duplicate_fingerprint=quote.duplicate_fingerprint,
                provenance_metadata=json.dumps({"notes": values["notes"]}) if values["notes"] else None,
                classification=FareClassification.MANUAL_PROVIDER_QUOTE.value,
                verification_status=VerificationStatus.UNREVIEWED.value,
            ))
        db.add_all(to_insert)
        db.flush()
        return len(to_insert), duplicate_messages
