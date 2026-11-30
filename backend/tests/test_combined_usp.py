from datetime import datetime, timezone
from pathlib import Path

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from backend.app.db.database import Base
from backend.app.models.models import FareObservation, ProviderVehicleCategory
from backend.app.provenance import FareClassification, VerificationStatus
from backend.app.schemas.schemas import FareSource
from backend.app.services import ml_service as ml_module
from backend.app.services.ml_service import MLFareService, compute_congestion_ratio
from backend.app.services.pricing_service import PricingService


@pytest.fixture
def db_session():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    try:
        yield session
    finally:
        session.close()
        engine.dispose()


def test_congestion_ratio_feature_in_verified_ml_pipeline(monkeypatch, tmp_path, db_session):
    cat = ProviderVehicleCategory(
        provider_code="uber",
        category_code="uber_go",
        display_name="Uber Go",
        vehicle_type="cab",
        base_fare=40.0,
        per_km_rate=12.0,
        minimum_fare=50.0,
    )
    db_session.add(cat)
    for i in range(35):
        dist = 4.0 + (i % 10)
        # Higher congestion in second half produces noticeably higher fares
        dur = dist * (1.8 if i < 18 else 3.2)
        fare = 40.0 + dist * 12.0 + dur * 2.5
        db_session.add(
            FareObservation(
                provider_code="uber",
                category_code="uber_go",
                pickup_lat=28.61 + (i % 5) * 0.005,
                pickup_lon=77.20 + (i % 5) * 0.005,
                drop_lat=28.65,
                drop_lon=77.24,
                distance_km=dist,
                duration_min=dur,
                quoted_fare=round(fare, 1),
                surge_multiplier=1.0,
                hour_of_day=9 if i >= 18 else 14,
                day_of_week=i % 5,
                is_weekend=False,
                is_peak_hour=i >= 18,
                source="LIVE_QUOTE",
                classification=FareClassification.VERIFIED_PROVIDER_QUOTE.value,
                verification_status=VerificationStatus.VERIFIED.value,
                quote_captured_at=datetime(2026, 1, 1, 9, 0),
                currency="INR",
                fare_type="EXACT",
                fare_min=round(fare, 1),
                fare_max=round(fare, 1),
            )
        )
    db_session.commit()

    from backend.app.db import database

    monkeypatch.setattr(database, "SessionLocal", sessionmaker(bind=db_session.get_bind()))
    monkeypatch.setattr(ml_module, "MODEL_DIR", str(tmp_path))

    service = MLFareService()
    assert "uber_uber_go" in service.models
    model = service.models["uber_uber_go"]
    assert getattr(model, "n_features_in_", None) == 9
    assert list(model.feature_names_in_) == [
        "distance_km",
        "duration_min",
        "congestion_ratio",
        "hour_of_day",
        "day_of_week",
        "is_weekend",
        "is_peak_hour",
        "pickup_lat",
        "pickup_lon",
    ]

    # Reload from SHA-256 metadata-verified artifact
    reloaded = MLFareService()
    assert "uber_uber_go" in reloaded.models
    assert list(Path(tmp_path).glob("uber_uber_go.eligible-v1-*.metadata.json"))

    # Use ML service through PricingService and verify congestion telemetry is attached
    from backend.app.services import pricing_service as pricing_module

    monkeypatch.setattr(pricing_module, "ml_service", reloaded)
    estimate = PricingService().get_ride_fare_estimate(
        db_session,
        provider_code="uber",
        category_code="uber_go",
        distance_km=8.0,
        duration_min=28.0,
        pickup_lat=28.62,
        pickup_lon=77.21,
        drop_lat=28.68,
        drop_lon=77.25,
        travel_dt=datetime(2026, 1, 1, 3, 30, tzinfo=timezone.utc),  # 09:00 IST peak
    )
    assert estimate.source == FareSource.ML_PREDICTED
    assert estimate.details["congestion_ratio"] == compute_congestion_ratio(8.0, 28.0)
    assert estimate.details["congestion_ratio"] > 1.4
    assert estimate.details["traffic_condition"] == "Heavy Congestion / Surge Active"
