from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import joblib
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from backend.app.db.database import Base
from backend.app.models.models import FareObservation, ProviderVehicleCategory
from backend.app.provenance import FareClassification, VerificationStatus
from backend.app.services import ml_service as ml_module
from backend.app.services.ml_service import MLFareService


def _category(provider="rapido", category="rapido_bike"):
    return ProviderVehicleCategory(
        provider_code=provider, category_code=category,
        display_name=f"{provider} {category}", vehicle_type="bike",
        base_fare=20, per_km_rate=7, minimum_fare=25,
    )


def _observation(provider="rapido", category="rapido_bike", **overrides):
    values = dict(
        provider_code=provider, category_code=category,
        pickup_lat=28.61, pickup_lon=77.20,
        drop_lat=28.62, drop_lon=77.21,
        distance_km=5, duration_min=20, quoted_fare=100,
        hour_of_day=12, day_of_week=0, source="LIVE_QUOTE",
        classification=FareClassification.VERIFIED_PROVIDER_QUOTE.value,
        verification_status=VerificationStatus.VERIFIED.value,
        quote_captured_at=datetime(2026, 1, 1, 12),
        currency="INR",
    )
    values.update(overrides)
    return FareObservation(**values)


@pytest.fixture
def db_session():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    try:
        yield session
    finally:
        session.close()


def test_training_eligibility_requires_exact_provider_and_category(db_session):
    category = _category()
    db_session.add_all([
        category,
        _observation(),
        _observation(provider="ola"),
        _observation(category="rapido_auto"),
        _observation(classification=None),
        _observation(classification=FareClassification.USER_REPORTED_QUOTE.value),
        _observation(classification=FareClassification.MANUAL_PROVIDER_QUOTE.value),
        _observation(verification_status=VerificationStatus.UNREVIEWED.value),
        _observation(verification_status=VerificationStatus.REJECTED.value),
        _observation(quoted_fare=-1),
        _observation(pickup_lat=91),
        _observation(quote_captured_at=None),
        _observation(source="OBSERVED"),
        _observation(quote_captured_at=datetime.now(timezone.utc) + timedelta(minutes=1)),
        _observation(quote_expires_at=datetime(2025, 1, 1)),
    ])
    db_session.commit()

    service = MLFareService.__new__(MLFareService)
    eligible = service._eligible_observations(db_session, category)
    assert len(eligible) == 2
    assert all(item.provider_code == "rapido" and item.category_code == "rapido_bike" for item in eligible)
    assert any(item.quote_expires_at == datetime(2025, 1, 1) for item in eligible)


def test_no_eligible_records_results_in_no_production_model(monkeypatch, tmp_path, db_session):
    db_session.add(_category())
    db_session.add(_observation(classification=FareClassification.SYNTHETIC_CALIBRATION.value))
    db_session.commit()
    session_factory = sessionmaker(bind=db_session.get_bind())
    from backend.app.db import database
    monkeypatch.setattr(database, "SessionLocal", session_factory)
    monkeypatch.setattr(ml_module, "MODEL_DIR", str(tmp_path))

    service = MLFareService()
    assert service.models == {}


def test_existing_untrusted_artifacts_cannot_bypass_eligibility(monkeypatch, tmp_path, db_session):
    db_session.add(_category())
    db_session.commit()
    session_factory = sessionmaker(bind=db_session.get_bind())
    from backend.app.db import database
    monkeypatch.setattr(database, "SessionLocal", session_factory)
    monkeypatch.setattr(ml_module, "MODEL_DIR", str(tmp_path))

    joblib.dump(object(), Path(tmp_path) / "rapido_rapido_bike.joblib")
    joblib.dump({"mae": 1, "mdae": 1, "e90": 1, "samples": 100},
                Path(tmp_path) / "rapido_rapido_bike_metrics.joblib")
    service = MLFareService()
    assert service.models == {}


def test_trusted_model_metadata_is_required(monkeypatch, tmp_path, db_session):
    db_session.add(_category())
    db_session.commit()
    session_factory = sessionmaker(bind=db_session.get_bind())
    from backend.app.db import database
    monkeypatch.setattr(database, "SessionLocal", session_factory)
    monkeypatch.setattr(ml_module, "MODEL_DIR", str(tmp_path))

    trusted_name = "rapido_rapido_bike.eligible-v1-test.joblib"
    joblib.dump(object(), Path(tmp_path) / trusted_name)
    (Path(tmp_path) / "rapido_rapido_bike.eligible-v1-test.metadata.json").write_text(
        "{\"provider_code\": \"rapido\"}", encoding="utf-8"
    )
    service = MLFareService()
    assert service.models == {}


def test_safe_fallback_when_no_trusted_model(monkeypatch, db_session):
    from backend.app.services import pricing_service as pricing_module
    from backend.app.schemas.schemas import FareSource

    db_session.add(_category())
    db_session.commit()
    empty_service = MLFareService.__new__(MLFareService)
    empty_service.models = {}
    empty_service.metrics = {}
    monkeypatch.setattr(pricing_module, "ml_service", empty_service)

    result = pricing_module.PricingService().get_ride_fare_estimate(
        db_session, "rapido", "rapido_bike", 5, 20,
        28.61, 77.20, 28.62, 77.21,
    )
    assert result.source == FareSource.ESTIMATED_FALLBACK
    assert result.confidence != "High"
