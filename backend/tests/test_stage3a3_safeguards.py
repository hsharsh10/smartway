from datetime import datetime, timezone
from types import SimpleNamespace

from backend.app.services.ml_service import MLFareService
from backend.app.schemas.schemas import FareEstimate, FareSource
from backend.app.temporal import delhi_temporal_features


def test_utc_to_ist_morning_peak_conversion():
    # 02:30 UTC is 08:00 in Delhi and is the existing morning peak boundary.
    features = delhi_temporal_features(datetime(2026, 1, 1, 2, 30, tzinfo=timezone.utc))
    assert features == {"hour_of_day": 8, "day_of_week": 3, "is_weekend": 0, "is_peak_hour": 1}


def test_utc_to_ist_date_rollover_and_weekend_boundary():
    features = delhi_temporal_features(datetime(2026, 1, 2, 19, 0, tzinfo=timezone.utc))
    assert features["hour_of_day"] == 0
    assert features["day_of_week"] == 5
    assert features["is_weekend"] == 1
    assert features["is_peak_hour"] == 0


def test_prediction_and_collection_share_temporal_semantics():
    utc_time = datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)
    assert delhi_temporal_features(utc_time) == delhi_temporal_features(utc_time.replace(tzinfo=None))


def test_ml_valid_fare_metadata_rejects_missing_currency_and_bad_range():
    service = MLFareService.__new__(MLFareService)
    base = dict(quoted_fare=100, distance_km=5, duration_min=20,
                pickup_lat=28.6, pickup_lon=77.2, drop_lat=28.7, drop_lon=77.3)
    assert service._valid_fare_metadata(SimpleNamespace(**base, currency=None, fare_type=None)) is False
    assert service._valid_fare_metadata(SimpleNamespace(**base, currency="INR", fare_type="RANGE", fare_min=120, fare_max=110)) is False
    assert service._valid_fare_metadata(SimpleNamespace(**base, currency="INR", fare_type="EXACT", fare_min=100, fare_max=100)) is True


def test_public_provenance_serialization_excludes_private_fields():
    estimate = FareEstimate(
        fare_inr=100, range_min=95, range_max=105, source=FareSource.OBSERVED,
        classification="VERIFIED_PROVIDER_QUOTE", verification_status="VERIFIED",
        verification_method="MANUAL_REVIEW", quote_captured_at=datetime(2026, 1, 1, 12),
    )
    payload = estimate.model_dump()
    assert payload["classification"] == "VERIFIED_PROVIDER_QUOTE"
    assert "evidence_uri" not in payload
    assert "collector_id" not in payload
    assert "reviewer_identifier" not in payload


def test_geometry_source_is_explicit_synthetic_fallback(monkeypatch):
    import backend.app.services.geometry_service as geometry
    geometry._GEOMETRY_CACHE.clear()
    geometry._GEOMETRY_SOURCE_CACHE.clear()
    monkeypatch.setattr(geometry, "_call_ola_directions", lambda *args: None)
    monkeypatch.setattr(geometry, "_call_google_routes_v2", lambda *args: None)
    monkeypatch.setattr(geometry, "_call_osrm_routing", lambda *args: None)
    geometry.get_leg_route_geometry(28.61, 77.20, 28.62, 77.21, "CAB")
    assert geometry.get_geometry_source(28.61, 77.20, 28.62, 77.21, "CAB") == "SYNTHETIC_CORRIDOR"
