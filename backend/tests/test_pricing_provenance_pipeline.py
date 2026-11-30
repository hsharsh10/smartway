from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from backend.app.models.models import FareObservation
from backend.app.schemas.schemas import (
    FareEstimate, FareSource, LocationInfo, ModeType, RouteLeg, SearchResponse,
)
from backend.app.db.database import Base
from backend.app.services.pricing_service import PricingService
from backend.app.services.routing_service import RoutingService


NOW = datetime(2026, 1, 1, 12, tzinfo=timezone.utc)


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    try:
        yield session
    finally:
        session.close()
        engine.dispose()


def add_quote(db, **overrides):
    values = dict(
        provider_code="uber",
        category_code="uber_go",
        pickup_lat=28.61,
        pickup_lon=77.20,
        drop_lat=28.62,
        drop_lon=77.21,
        distance_km=5.0,
        duration_min=20.0,
        quoted_fare=150.0,
        surge_multiplier=1.0,
        hour_of_day=12,
        day_of_week=0,
        source="LIVE_QUOTE",
        recorded_at=NOW.replace(tzinfo=None),
        classification="VERIFIED_PROVIDER_QUOTE",
        verification_status="VERIFIED",
        quote_captured_at=NOW.replace(tzinfo=None),
        quote_expires_at=(NOW + timedelta(minutes=10)).replace(tzinfo=None),
    )
    values.update(overrides)
    row = FareObservation(**values)
    db.add(row)
    db.commit()
    return row


def make_leg(route_id, seq, mode, fare, estimate):
    return RouteLeg(
        leg_id=f"{route_id}_{seq}", sequence=seq, mode=mode, provider="Test",
        start_location=LocationInfo(name="A", latitude=28.61, longitude=77.20),
        end_location=LocationInfo(name="B", latitude=28.62, longitude=77.21),
        distance_meters=1000.0, duration_seconds=600.0, fare=fare,
        start_time="12:00", end_time="12:10", encoded_polyline="?",
        decoded_coordinates=[[28.61, 77.20], [28.62, 77.21]],
        fare_estimate=estimate,
    )


def test_direct_provider_fallback_preserves_truthful_provenance(monkeypatch):
    service = RoutingService()
    fallback = FareEstimate(
        fare_inr=180.0, range_min=158.4, range_max=207.0,
        confidence="Medium", source=FareSource.ESTIMATED_FALLBACK,
        data_freshness_desc="provider estimated fallback",
    )
    monkeypatch.setattr(
        "backend.app.services.routing_service.get_leg_route_geometry",
        lambda *args: (1000.0, 600.0, "?", [[28.61, 77.20], [28.62, 77.21]]),
    )
    leg = service._build_leg(
        "r", 1, ModeType.AUTO, "Rapido", "A", 28.61, 77.20,
        "B", 28.62, 77.21, 180.0, "ride", "#000", NOW,
        fare_estimate=fallback,
    )
    assert leg.fare_estimate.source == FareSource.ESTIMATED_FALLBACK
    assert leg.fare_estimate.confidence == "Medium"
    assert (leg.fare_estimate.range_min, leg.fare_estimate.range_max) == (158.4, 207.0)


def test_multimodal_confidence_and_ranges_use_paid_components():
    service = RoutingService()
    auto = FareEstimate(
        fare_inr=120.0, range_min=100.0, range_max=145.0,
        confidence="Medium", source=FareSource.ESTIMATED_FALLBACK,
    )
    metro = FareEstimate(
        fare_inr=40.0, range_min=40.0, range_max=40.0,
        confidence="High", source=FareSource.ESTIMATED_FALLBACK,
        is_official_tariff=True,
    )
    walk = FareEstimate(
        fare_inr=0.0, range_min=0.0, range_max=0.0,
        confidence="Low", source=FareSource.ESTIMATED_FALLBACK,
    )
    route = service._assemble_route(
        "r", "Hybrid", "AUTO + METRO + WALK", "HYBRID", [],
        [make_leg("r", 1, ModeType.AUTO, 120.0, auto),
         make_leg("r", 2, ModeType.METRO, 40.0, metro),
         make_leg("r", 3, ModeType.WALK, 0.0, walk)],
        fare_estimate=None, direct_cab_fare=200.0,
    )
    assert route.fare_estimate.confidence == "Medium"
    assert route.fare_estimate.source == FareSource.ESTIMATED_FALLBACK
    assert route.fare_estimate.range_min == 140.0
    assert route.fare_estimate.range_max == 185.0
    assert route.fare_estimate.range_min <= route.total_fare_inr <= route.fare_estimate.range_max
    assert route.total_fare_inr == sum(leg.fare for leg in route.legs)
    assert route.fare_estimate.is_official_tariff is False


def test_official_tariff_metadata_and_legacy_serialization(db):
    estimate = PricingService().get_ride_fare_estimate(
        db=db, provider_code="delhi_govt", category_code="govt_metered_auto",
        distance_km=5.0, duration_min=20.0, pickup_lat=28.61, pickup_lon=77.20,
        drop_lat=28.62, drop_lon=77.21, travel_dt=NOW,
    )
    assert estimate.source == FareSource.ESTIMATED_FALLBACK
    assert estimate.is_official_tariff is True
    old_payload = FareEstimate(fare_inr=10.0, range_min=10.0, range_max=10.0).model_dump()
    assert old_payload["fare_inr"] == 10.0
    assert old_payload["source"] == FareSource.ML_PREDICTED
    assert SearchResponse.model_fields["disclaimer"].default.find("ML") == -1


def test_verified_quote_only_qualifies_and_capture_clock_is_authoritative(db, monkeypatch):
    service = PricingService()
    add_quote(db)
    monkeypatch.setattr(
        "backend.app.services.pricing_service.ml_service.predict_fare",
        lambda **kwargs: (_ for _ in ()).throw(RuntimeError("no trusted model")),
    )
    estimate = service.get_ride_fare_estimate(
        db, "uber", "uber_go", 5.0, 20.0, 28.61, 77.20, 28.62, 77.21, NOW,
    )
    assert estimate.source == FareSource.OBSERVED

    db.query(FareObservation).delete()
    db.commit()
    add_quote(db, verification_status="UNREVIEWED")
    assert service.get_ride_fare_estimate(
        db, "uber", "uber_go", 5.0, 20.0, 28.61, 77.20, 28.62, 77.21, NOW,
    ).source == FareSource.ESTIMATED_FALLBACK

    db.query(FareObservation).delete()
    db.commit()
    add_quote(db, quote_captured_at=(NOW + timedelta(seconds=1)).replace(tzinfo=None))
    assert service.get_ride_fare_estimate(
        db, "uber", "uber_go", 5.0, 20.0, 28.61, 77.20, 28.62, 77.21, NOW,
    ).source == FareSource.ESTIMATED_FALLBACK

    db.query(FareObservation).delete()
    db.commit()
    add_quote(db, quote_expires_at=(NOW - timedelta(seconds=1)).replace(tzinfo=None))
    assert service.get_ride_fare_estimate(
        db, "uber", "uber_go", 5.0, 20.0, 28.61, 77.20, 28.62, 77.21, NOW,
    ).source == FareSource.ESTIMATED_FALLBACK


def test_manual_provider_quote_is_excluded_from_tier_two(db, monkeypatch):
    add_quote(db, classification="MANUAL_PROVIDER_QUOTE")
    monkeypatch.setattr(
        "backend.app.services.pricing_service.ml_service.predict_fare",
        lambda **kwargs: (_ for _ in ()).throw(RuntimeError("no trusted model")),
    )
    result = PricingService().get_ride_fare_estimate(
        db, "uber", "uber_go", 5.0, 20.0, 28.61, 77.20, 28.62, 77.21, NOW,
    )
    assert result.source == FareSource.ESTIMATED_FALLBACK
