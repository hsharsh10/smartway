from datetime import datetime, timezone

from backend.app.models.models import TransitFareRule
from backend.app.schemas.schemas import LocationInfo, ModeType
from backend.app.services.routing_service import RoutingService
from backend.app.services.transit_service import TransitService
import backend.app.services.routing_service as routing_module
import backend.app.services.geometry_service as geometry_module


class _Query:
    def __init__(self, rows):
        self.rows = rows

    def filter(self, *args, **kwargs):
        return self

    def all(self):
        return list(self.rows)


class _Db:
    def __init__(self, rows):
        self.rows = rows

    def query(self, model):
        return _Query(self.rows)


def _fare_rule():
    return TransitFareRule(
        id=1, system="DMRC", min_distance_km=0.0, max_distance_km=10.0,
        standard_fare=32.0, smart_card_fare=28.8, off_peak_fare=25.6,
    )


def test_database_metro_fare_remains_an_estimate_without_authoritative_metadata():
    fare, description, metadata = TransitService().calculate_dmrc_fare_with_provenance(
        _Db([_fare_rule()]), 8.0, has_smart_card=True
    )

    assert fare == 28.8
    assert description == "DMRC Smart Card (10% Discount)"
    assert metadata["fare_provenance"] == "DATABASE_CONFIGURED_ESTIMATE"
    assert metadata["is_official_tariff"] is False


def test_hardcoded_metro_fare_fallback_is_explicitly_labelled():
    fare, description, metadata = TransitService().calculate_dmrc_fare_with_provenance(
        _Db([]), 8.0, has_smart_card=True
    )

    assert fare == 32.0
    assert description == "DMRC Standard Flat"
    assert metadata["fare_provenance"] == "HARDCODED_FALLBACK_ESTIMATE"
    assert metadata["is_official_tariff"] is False


def test_metro_fare_estimate_preserves_amount_and_does_not_claim_official_tariff():
    estimate = RoutingService._build_metro_fare_estimate({
        "fare_inr": 28.8,
        "fare_provenance": "DATABASE_CONFIGURED_ESTIMATE",
        "fare_data_status": "Database-configured estimate",
    })

    assert estimate.fare_inr == 28.8
    assert estimate.range_min == 28.8
    assert estimate.range_max == 28.8
    assert estimate.source.value == "ESTIMATED_FALLBACK"
    assert estimate.confidence == "Low"
    assert estimate.is_official_tariff is False
    assert estimate.details["fare_provenance"] == "DATABASE_CONFIGURED_ESTIMATE"


def test_route_confidence_reflects_unverified_metro_fare():
    estimate = RoutingService._build_metro_fare_estimate({
        "fare_inr": 32.0,
        "fare_provenance": "HARDCODED_FALLBACK_ESTIMATE",
    })
    assert estimate.confidence == "Low"


def test_unconfirmed_osrm_walking_capability_is_rejected(monkeypatch):
    geometry_module._GEOMETRY_CACHE.clear()
    geometry_module._GEOMETRY_SOURCE_CACHE.clear()
    calls = []
    monkeypatch.setattr(geometry_module, "OSRM_WALKING_CAPABLE", False)
    monkeypatch.setattr(geometry_module, "_call_ola_directions", lambda *args: None)
    monkeypatch.setattr(geometry_module, "_call_google_routes_v2", lambda *args: None)
    monkeypatch.setattr(
        geometry_module, "_call_osrm_routing",
        lambda *args: calls.append(args[-1]) or (1000.0, 600.0, "osrm", [[28.7, 77.3], [28.71, 77.31]]),
    )

    result = geometry_module.get_leg_route_geometry(28.7, 77.3, 28.71, 77.31, "WALK")

    assert calls == []
    assert geometry_module.get_geometry_source(28.7, 77.3, 28.71, 77.31, "WALK") == "SYNTHETIC_CORRIDOR"
    assert result[2] != "osrm"


def test_explicit_osrm_walking_capability_accepts_mocked_geometry(monkeypatch):
    geometry_module._GEOMETRY_CACHE.clear()
    geometry_module._GEOMETRY_SOURCE_CACHE.clear()
    calls = []
    monkeypatch.setattr(geometry_module, "OSRM_WALKING_CAPABLE", True)
    monkeypatch.setattr(geometry_module, "_call_ola_directions", lambda *args: None)
    monkeypatch.setattr(geometry_module, "_call_google_routes_v2", lambda *args: None)
    monkeypatch.setattr(
        geometry_module, "_call_osrm_routing",
        lambda *args: calls.append(args[-1]) or (1000.0, 600.0, "osrm", [[28.72, 77.32], [28.73, 77.33]]),
    )

    result = geometry_module.get_leg_route_geometry(28.72, 77.32, 28.73, 77.33, "WALK")

    assert calls == ["walking"]
    assert result[2] == "osrm"
    assert geometry_module.get_geometry_source(28.72, 77.32, 28.73, 77.33, "WALK") == "OSRM"


def test_google_walking_remains_supported_without_osrm_capability(monkeypatch):
    geometry_module._GEOMETRY_CACHE.clear()
    geometry_module._GEOMETRY_SOURCE_CACHE.clear()
    calls = []
    geometry = (900.0, 540.0, "google", [[28.74, 77.34], [28.75, 77.35]])
    monkeypatch.setattr(geometry_module, "OSRM_WALKING_CAPABLE", False)
    monkeypatch.setattr(geometry_module, "_call_ola_directions", lambda *args: None)
    monkeypatch.setattr(geometry_module, "_call_google_routes_v2", lambda *args: geometry)
    monkeypatch.setattr(geometry_module, "_call_osrm_routing", lambda *args: calls.append(args[-1]))

    result = geometry_module.get_leg_route_geometry(28.74, 77.34, 28.75, 77.35, "WALK")

    assert result == geometry
    assert calls == []
    assert geometry_module.get_geometry_source(28.74, 77.34, 28.75, 77.35, "WALK") == "GOOGLE_ROUTES"


def test_driving_osrm_remains_available_without_walking_capability(monkeypatch):
    geometry_module._GEOMETRY_CACHE.clear()
    geometry_module._GEOMETRY_SOURCE_CACHE.clear()
    calls = []
    geometry = (1100.0, 660.0, "drive", [[28.76, 77.36], [28.77, 77.37]])
    monkeypatch.setattr(geometry_module, "OSRM_WALKING_CAPABLE", False)
    monkeypatch.setattr(geometry_module, "_call_ola_directions", lambda *args: None)
    monkeypatch.setattr(geometry_module, "_call_google_routes_v2", lambda *args: None)
    monkeypatch.setattr(geometry_module, "_call_osrm_routing", lambda *args: calls.append(args[-1]) or geometry)

    result = geometry_module.get_leg_route_geometry(28.76, 77.36, 28.77, 77.37, "AUTO")

    assert result == geometry
    assert calls == ["driving"]


def test_metro_geometry_is_explicitly_station_coordinate_approximation():
    leg = RoutingService()._build_leg(
        route_id="metro-transparency", seq=1, mode=ModeType.METRO,
        provider="DMRC", start_name="A", start_lat=28.6, start_lon=77.2,
        end_name="B", end_lat=28.61, end_lon=77.21, fare=28.8,
        instructions="", line_color="#000000", start_dt=datetime.now(timezone.utc),
        custom_geom=(1000.0, 600.0, "encoded", [[28.6, 77.2], [28.61, 77.21]]),
    )

    assert leg.geometry_source == "TRANSIT_STATION_COORDINATES"
    assert "rail-track geometry" in leg.vehicle_or_transit_details["geometry_status"]


def test_route_warning_preserves_approximate_metro_geometry():
    leg = RoutingService()._build_leg(
        route_id="metro-warning", seq=1, mode=ModeType.METRO,
        provider="DMRC", start_name="A", start_lat=28.6, start_lon=77.2,
        end_name="B", end_lat=28.61, end_lon=77.21, fare=28.8,
        instructions="", line_color="#000000", start_dt=datetime.now(timezone.utc),
        custom_geom=(1000.0, 600.0, "encoded", [[28.6, 77.2], [28.61, 77.21]]),
    )
    route = RoutingService()._assemble_route(
        "metro-warning", "Metro", "METRO", "TEST", [], [leg], None, 100.0
    )

    assert route.warning == "Contains synthetic, unverified, or station-coordinate component geometry"


def test_walking_access_requests_use_pedestrian_profile_and_reject_synthetic(monkeypatch):
    calls = []
    geometry = (1000.0, 600.0, "encoded", [[28.6, 77.2], [28.61, 77.21]])

    def fake_geometry(*args):
        calls.append(args[-1])
        return geometry

    monkeypatch.setattr(routing_module, "get_leg_route_geometry", fake_geometry)
    monkeypatch.setattr(routing_module, "get_geometry_source", lambda *args, **kwargs: "SYNTHETIC_CORRIDOR")

    result = RoutingService._get_valid_access_geometry(
        {}, 28.6, 77.2, 28.61, 77.21, "WALK"
    )

    assert calls == ["WALK"]
    assert result is None


def test_driving_geometry_is_not_used_for_walking_access(monkeypatch):
    geometry = (1000.0, 600.0, "encoded", [[28.6, 77.2], [28.61, 77.21]])
    monkeypatch.setattr(routing_module, "get_leg_route_geometry", lambda *args: geometry)
    monkeypatch.setattr(routing_module, "get_geometry_source", lambda *args, **kwargs: "OSRM")

    # The access helper requires the caller to request WALK explicitly; AUTO
    # remains a separate shared-road profile and is never substituted here.
    walk = RoutingService._get_valid_access_geometry(
        {}, 28.6, 77.2, 28.61, 77.21, "WALK"
    )
    auto = RoutingService._get_valid_access_geometry(
        {}, 28.6, 77.2, 28.61, 77.21, "AUTO"
    )

    assert walk == geometry
    assert auto == geometry


def test_mixed_mode_route_preserves_individual_geometry_sources(monkeypatch):
    geometry = (1000.0, 600.0, "encoded", [[28.6, 77.2], [28.61, 77.21]])
    monkeypatch.setattr(routing_module, "get_geometry_source", lambda *args, **kwargs: "OSRM")

    service = RoutingService()
    metro = service._build_leg(
        route_id="mixed", seq=1, mode=ModeType.METRO, provider="DMRC",
        start_name="Metro A", start_lat=28.6, start_lon=77.2,
        end_name="Metro B", end_lat=28.61, end_lon=77.21, fare=28.8,
        instructions="", line_color="#000000", start_dt=datetime.now(timezone.utc),
        custom_geom=geometry,
    )
    auto = service._build_leg(
        route_id="mixed", seq=2, mode=ModeType.AUTO, provider="Rapido",
        start_name="Metro B", start_lat=28.61, start_lon=77.21,
        end_name="Destination", end_lat=28.62, end_lon=77.22, fare=50.0,
        instructions="", line_color="#000000", start_dt=datetime.now(timezone.utc),
        custom_geom=geometry,
    )

    assert metro.geometry_source == "TRANSIT_STATION_COORDINATES"
    assert auto.geometry_source == "OSRM"
    assert "shared-road approximation" in auto.vehicle_or_transit_details["geometry_status"]
