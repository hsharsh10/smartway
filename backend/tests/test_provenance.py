from datetime import datetime, timezone

import pytest
from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.orm import sessionmaker

from backend.app.api.fares import FareObservationSubmit, record_fare_observation
from backend.app.db.database import Base
from backend.app.db.migrations import migrate_sqlite_database
from backend.app.models.models import FareObservation, FareObservationReview, ProviderVehicleCategory
from backend.app.provenance import FareClassification, VerificationStatus


def _historical_database(tmp_path):
    database_path = tmp_path / "historical.db"
    engine = create_engine(f"sqlite:///{database_path}")
    with engine.begin() as connection:
        connection.execute(text("""
            CREATE TABLE fare_observations (
                id INTEGER PRIMARY KEY,
                provider_code VARCHAR(50) NOT NULL,
                category_code VARCHAR(50) NOT NULL,
                pickup_lat FLOAT NOT NULL,
                pickup_lon FLOAT NOT NULL,
                drop_lat FLOAT NOT NULL,
                drop_lon FLOAT NOT NULL,
                distance_km FLOAT NOT NULL,
                duration_min FLOAT NOT NULL,
                quoted_fare FLOAT NOT NULL,
                surge_multiplier FLOAT,
                hour_of_day INTEGER NOT NULL,
                day_of_week INTEGER NOT NULL,
                is_weekend BOOLEAN,
                is_peak_hour BOOLEAN,
                source VARCHAR(50),
                recorded_at DATETIME
            )
        """))
    with engine.begin() as connection:
        connection.execute(text("""
            INSERT INTO fare_observations (
                provider_code, category_code, pickup_lat, pickup_lon,
                drop_lat, drop_lon, distance_km, duration_min, quoted_fare,
                surge_multiplier, hour_of_day, day_of_week, is_weekend,
                is_peak_hour, source, recorded_at
            ) VALUES (
                'rapido', 'rapido_bike', 28.61, 77.20, 28.62, 77.21,
                5, 20, 100, 1, 12, 0, 0, 0, 'OBSERVED', '2026-01-01 12:00:00'
            )
        """))
    return engine, database_path


def test_migration_preserves_historical_rows_and_source(tmp_path):
    engine, database_path = _historical_database(tmp_path)
    before = engine.connect().execute(text(
        "SELECT id, source FROM fare_observations ORDER BY id"
    )).all()

    migrate_sqlite_database(engine)

    after = engine.connect().execute(text(
        "SELECT id, source FROM fare_observations ORDER BY id"
    )).all()
    columns = {column["name"] for column in inspect(engine).get_columns("fare_observations")}
    assert after == before
    assert len(after) == 1
    assert "classification" in columns
    assert database_path.with_name("historical.db.pre-provenance.bak").exists()
    assert database_path.with_name("historical.db.pre-stage3a1.bak").exists()


def test_migration_is_safe_to_rerun(tmp_path):
    engine, _ = _historical_database(tmp_path)
    migrate_sqlite_database(engine)
    first = engine.connect().execute(text("SELECT COUNT(*) FROM fare_observations")).scalar_one()
    migrate_sqlite_database(engine)
    second = engine.connect().execute(text("SELECT COUNT(*) FROM fare_observations")).scalar_one()
    versions = engine.connect().execute(text("SELECT COUNT(*) FROM schema_migrations")).scalar_one()
    assert first == second == 1
    assert versions == 3


def test_new_schema_contains_provenance_fields(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'new.db'}")
    migrate_sqlite_database(engine)
    columns = {column["name"] for column in inspect(engine).get_columns("fare_observations")}
    assert {
        "classification", "verification_status", "verification_method",
        "quote_captured_at", "ingested_at", "quote_expires_at", "evidence_uri",
        "evidence_sha256", "collector_id", "collection_session_id",
        "provider_quote_id", "provenance_metadata",
        "provider_product_name", "currency", "fare_min", "fare_max", "fare_type",
        "provider_distance_km", "provider_duration_min", "distance_source",
        "duration_source", "discount_amount", "surge_displayed", "duplicate_fingerprint",
    }.issubset(columns)
    assert "fare_observation_reviews" in inspect(engine).get_table_names()


def test_legacy_observation_fields_remain_nullable(db_session):
    record = FareObservation(
        provider_code="rapido", category_code="rapido_bike",
        pickup_lat=28.61, pickup_lon=77.20, drop_lat=28.62, drop_lon=77.21,
        distance_km=5, duration_min=20, quoted_fare=100,
        hour_of_day=12, day_of_week=0,
    )
    db_session.add(record)
    db_session.commit()
    assert record.provider_product_name is None
    assert record.fare_min is None
    assert record.fare_max is None
    assert record.currency is None


def _valid_submission(**overrides):
    values = dict(
        provider_code="rapido", category_code="rapido_bike",
        pickup_lat=28.61, pickup_lon=77.20, drop_lat=28.62, drop_lon=77.21,
        distance_km=5, duration_min=20, quoted_fare=100, surge_multiplier=1,
        quote_captured_at=datetime(2026, 1, 1, 12, tzinfo=timezone.utc),
    )
    values.update(overrides)
    return FareObservationSubmit(**values)


def test_user_submission_is_unreviewed_user_report(db_session):
    db_session.add(ProviderVehicleCategory(
        provider_code="rapido", category_code="rapido_bike", display_name="Rapido Bike",
        vehicle_type="bike", base_fare=20, per_km_rate=7, minimum_fare=25,
    ))
    db_session.commit()
    response = record_fare_observation(_valid_submission(), db_session)
    record = db_session.query(FareObservation).one()
    assert response["status"] == "success"
    assert record.classification == FareClassification.USER_REPORTED_QUOTE.value
    assert record.verification_status == VerificationStatus.UNREVIEWED.value
    assert record.ingested_at is not None
    assert record.quote_captured_at == datetime(2026, 1, 1, 12)


def test_user_submission_cannot_self_verify(db_session):
    db_session.add(ProviderVehicleCategory(
        provider_code="rapido", category_code="rapido_bike", display_name="Rapido Bike",
        vehicle_type="bike", base_fare=20, per_km_rate=7, minimum_fare=25,
    ))
    db_session.commit()
    submission = _valid_submission()
    # The submission schema has no client-controlled classification/status fields.
    assert not hasattr(submission, "verification_status")
    record_fare_observation(submission, db_session)
    record = db_session.query(FareObservation).one()
    assert record.verification_status != VerificationStatus.VERIFIED.value


def test_invalid_provider_category_is_rejected(db_session):
    with pytest.raises(HTTPException) as error:
        record_fare_observation(_valid_submission(provider_code="unknown"), db_session)
    assert error.value.status_code == 400


@pytest.mark.parametrize("field,value", [
    ("pickup_lat", 91), ("pickup_lon", 181), ("distance_km", -1),
    ("duration_min", -1), ("quoted_fare", 0), ("pickup_lat", float("nan")),
    ("pickup_lon", float("inf")),
])
def test_invalid_submission_values_are_rejected(field, value):
    with pytest.raises(ValidationError):
        _valid_submission(**{field: value})


def test_seed_records_are_explicitly_synthetic(monkeypatch, tmp_path):
    # This verifies the seed constructor's classification without changing the
    # application's configured database.
    from backend.app.seed_data import seed as seed_module

    engine = create_engine(f"sqlite:///{tmp_path / 'seed.db'}")
    Session = sessionmaker(bind=engine)
    monkeypatch.setattr(seed_module, "engine", engine)
    monkeypatch.setattr(seed_module, "SessionLocal", Session)
    seed_module.seed_database()
    db = Session()
    try:
        assert db.query(FareObservation).count() == 1200
        assert db.query(FareObservation).filter(
            FareObservation.classification == FareClassification.SYNTHETIC_CALIBRATION.value
        ).count() == 1200
    finally:
        db.close()


def test_manual_provider_quote_is_distinct_and_review_events_persist(db_session):
    observation = FareObservation(
        provider_code="rapido", category_code="rapido_bike",
        pickup_lat=28.61, pickup_lon=77.20, drop_lat=28.62, drop_lon=77.21,
        distance_km=5, duration_min=20, quoted_fare=100,
        hour_of_day=12, day_of_week=0, source="LIVE_QUOTE",
        classification=FareClassification.MANUAL_PROVIDER_QUOTE.value,
        verification_status=VerificationStatus.UNREVIEWED.value,
    )
    db_session.add(observation)
    db_session.commit()
    review = FareObservationReview(
        observation_id=observation.id,
        previous_verification_status=VerificationStatus.UNREVIEWED.value,
        new_verification_status=VerificationStatus.VERIFIED.value,
        reviewer_identifier="pilot-reviewer",
        review_method="MANUAL_EVIDENCE_REVIEW",
        reviewed_at=datetime(2026, 1, 1, 12),
        review_reason="Evidence matched submitted quote",
        evidence_checked=True,
        evidence_sha256_at_review="a" * 64,
    )
    db_session.add(review)
    db_session.commit()
    stored = db_session.query(FareObservationReview).one()
    assert stored.observation_id == observation.id
    assert stored.new_verification_status == VerificationStatus.VERIFIED.value


@pytest.fixture
def db_session():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    try:
        yield session
    finally:
        session.close()
