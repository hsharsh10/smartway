import csv
import hashlib
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from backend.app.models.models import Base, FareObservation, FareObservationReview, ProviderVehicleCategory
from backend.app.provenance import FareClassification, VerificationStatus
from backend.app.services.quote_collection_service import CSV_FIELDS, QuoteCollectionService
from backend.app.services.quote_review_service import QuoteReviewService


@pytest.fixture
def quote_context(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'quotes.db'}")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    session.add(ProviderVehicleCategory(
        provider_code="uber", category_code="uber_go", display_name="Go",
        vehicle_type="cab", base_fare=40, per_km_rate=12, per_minute_rate=1,
        minimum_fare=50,
    ))
    session.commit()
    evidence = tmp_path / "evidence"
    evidence.mkdir()
    (evidence / "quote.txt").write_text("redacted evidence", encoding="utf-8")
    return session, evidence, tmp_path


def _row(evidence, **changes):
    captured = (datetime.now(timezone.utc) - timedelta(minutes=2)).replace(microsecond=0).isoformat()
    values = {
        "provider_code": "uber", "provider_product_name": "Go", "category_code": "uber_go",
        "pickup_lat": "28.6139", "pickup_lon": "77.2090", "drop_lat": "28.6200", "drop_lon": "77.2150",
        "distance_km": "2.5", "duration_min": "12", "provider_distance_km": "",
        "provider_duration_min": "", "distance_source": "SMARTWAY", "duration_source": "SMARTWAY",
        "fare_type": "EXACT", "quoted_fare": "120", "fare_min": "120", "fare_max": "120",
        "currency": "INR", "quote_captured_at": captured, "quote_expires_at": "",
        "collector_id": "collector-1", "collection_session_id": "session-1", "provider_quote_id": "quote-1",
        "evidence_uri": "quote.txt", "evidence_sha256": hashlib.sha256(b"redacted evidence").hexdigest(),
        "discount_amount": "", "surge_multiplier": "", "surge_displayed": "", "notes": "pilot",
    }
    values.update(changes)
    return values


def _write_csv(path, rows):
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=CSV_FIELDS)
        writer.writeheader()
        writer.writerows(rows)


def test_dry_run_and_valid_import_are_non_live_and_unreviewed(quote_context):
    db, evidence, tmp_path = quote_context
    path = tmp_path / "quotes.csv"
    _write_csv(path, [_row(evidence)])
    service = QuoteCollectionService(evidence)
    valid, errors = service.validate_csv(path, db)
    assert not errors
    assert db.query(FareObservation).count() == 0
    inserted, _ = service.insert_validated(db, valid)
    db.commit()
    observation = db.query(FareObservation).one()
    assert inserted == 1
    assert observation.source == "MANUAL_COLLECTION"
    assert observation.classification == FareClassification.MANUAL_PROVIDER_QUOTE.value
    assert observation.verification_status == VerificationStatus.UNREVIEWED.value
    assert observation.quoted_fare == 120
    assert observation.fare_min == observation.fare_max == 120


def test_timezone_normalization_and_range_only_blocker(quote_context):
    db, evidence, tmp_path = quote_context
    service = QuoteCollectionService(evidence)
    path = tmp_path / "quotes.csv"
    row = _row(evidence, quote_captured_at="2026-01-01T17:30:00+05:30")
    _write_csv(path, [row])
    valid, errors = service.validate_csv(path, db)
    assert not errors
    assert valid[0].values["quote_captured_at"] == datetime(2026, 1, 1, 12, 0)
    range_row = _row(evidence, fare_type="RANGE", quoted_fare="", fare_min="100", fare_max="150")
    _write_csv(path, [range_row])
    _, errors = service.validate_csv(path, db)
    assert "quoted_fare" in errors[0]


@pytest.mark.parametrize("changes", [
    {"provider_code": "unknown"},
    {"pickup_lat": "nan"},
    {"quoted_fare": "-1"},
    {"quote_captured_at": "2026-01-01T00:00:00"},
])
def test_invalid_collection_rows_are_rejected(quote_context, changes):
    db, evidence, tmp_path = quote_context
    path = tmp_path / "quotes.csv"
    _write_csv(path, [_row(evidence, **changes)])
    _, errors = QuoteCollectionService(evidence).validate_csv(path, db)
    assert errors


def test_duplicate_policies(quote_context):
    db, evidence, tmp_path = quote_context
    service = QuoteCollectionService(evidence)
    path = tmp_path / "quotes.csv"
    row = _row(evidence)
    _write_csv(path, [row])
    valid, errors = service.validate_csv(path, db)
    assert not errors
    service.insert_validated(db, valid)
    db.commit()
    valid, errors = service.validate_csv(path, db)
    assert not errors and valid[0].exact_duplicate
    inserted, messages = service.insert_validated(db, valid)
    assert inserted == 0 and "exact duplicate" in messages[0]
    probable = _row(evidence, provider_quote_id="quote-2", quote_captured_at=row["quote_captured_at"])
    _write_csv(path, [probable])
    valid, errors = service.validate_csv(path, db)
    assert not errors and valid[0].probable_duplicate
    with pytest.raises(ValueError, match="probable duplicate"):
        service.insert_validated(db, valid)


def test_evidence_security_and_csv_cannot_self_verify(quote_context):
    db, evidence, tmp_path = quote_context
    service = QuoteCollectionService(evidence)
    path = tmp_path / "quotes.csv"
    _write_csv(path, [_row(evidence, evidence_uri="..\\outside.txt")])
    _, errors = service.validate_csv(path, db)
    assert "approved private evidence" in errors[0]
    _write_csv(path, [_row(evidence)])
    valid, errors = service.validate_csv(path, db)
    assert not errors
    service.insert_validated(db, valid)
    db.commit()
    assert db.query(FareObservation).one().verification_status == VerificationStatus.UNREVIEWED.value


def test_review_requires_evidence_confirmation_and_appends_history(quote_context):
    db, evidence, tmp_path = quote_context
    service = QuoteCollectionService(evidence)
    path = tmp_path / "quotes.csv"
    _write_csv(path, [_row(evidence)])
    valid, errors = service.validate_csv(path, db)
    assert not errors
    service.insert_validated(db, valid)
    db.commit()
    review = QuoteReviewService()
    observation = db.query(FareObservation).one()
    with pytest.raises(ValueError, match="explicit evidence"):
        review.review(db, observation.id, new_status="VERIFIED", reviewer_identifier="reviewer-1",
                      review_method="MANUAL_EVIDENCE_REVIEW", reason="checked",
                      evidence_root=evidence)
    reviewed, event = review.review(db, observation.id, new_status="VERIFIED", reviewer_identifier="reviewer-1",
                                    review_method="MANUAL_EVIDENCE_REVIEW", reason="checked",
                                    evidence_root=evidence, evidence_confirmed=True)
    assert reviewed.verification_status == VerificationStatus.VERIFIED.value
    assert event.evidence_checked is True
    assert db.query(FareObservationReview).count() == 1
    with pytest.raises(ValueError, match="only unreviewed"):
        review.review(db, observation.id, new_status="REJECTED", reviewer_identifier="reviewer-1",
                      review_method="MANUAL_EVIDENCE_REVIEW", reason="again", evidence_root=evidence)
