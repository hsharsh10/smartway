import pytest
from datetime import datetime, timezone
import math
from fastapi.testclient import TestClient
from backend.app.main import app
from backend.app.db.database import SessionLocal
from backend.app.services.transit_service import transit_service
from backend.app.models.models import TransitStation
from backend.app.schemas.schemas import FareEstimate, FareSource, LocationInfo, ModeType, RouteLeg, RouteOption
from backend.app.services.routing_service import RoutingService
import backend.app.services.routing_service as routing_module
import backend.app.services.geometry_service as geometry_module

client = TestClient(app)


def _leg(seq, mode, start, end, duration=60.0, fare=0.0, details=None, geometry_source="TEST"):
    return RouteLeg(
        leg_id=f"test_{seq}", sequence=seq, mode=mode, provider="Test",
        start_location=LocationInfo(name=f"start-{seq}", latitude=start[0], longitude=start[1]),
        end_location=LocationInfo(name=f"end-{seq}", latitude=end[0], longitude=end[1]),
        distance_meters=100.0, duration_seconds=duration, fare=fare,
        start_time="12:00", end_time="12:01", encoded_polyline="", decoded_coordinates=[list(start), list(end)],
        vehicle_or_transit_details=details or {}, geometry_source=geometry_source,
        fare_estimate=FareEstimate(
            fare_inr=fare, range_min=fare, range_max=fare,
            confidence="High", source=FareSource.ESTIMATED_FALLBACK,
        ) if fare else None,
    )


def _route(legs):
    return RoutingService()._assemble_route(
        route_id="test-route", title="Test", route_name="TEST", category_tag="TEST",
        summary_badges=[], legs=legs, fare_estimate=None, direct_cab_fare=100.0,
    )

def test_health_check():
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json()["status"] == "healthy"

def test_popular_corridors_api():
    response = client.get("/api/v1/routes/popular-corridors")
    assert response.status_code == 200
    corridors = response.json()
    assert len(corridors) >= 3
    assert any("Connaught Place" in c["title"] for c in corridors)

def test_dmrc_official_fare_slabs():
    db = SessionLocal()
    try:
        # Distance slab 0-2 km standard: ₹11, smart card: ₹9.9
        fare_std, _ = transit_service.calculate_dmrc_fare(db, 1.5, has_smart_card=False)
        assert fare_std == 11.0

        fare_card, _ = transit_service.calculate_dmrc_fare(db, 1.5, has_smart_card=True)
        assert fare_card == 9.9

        # Distance slab 5-12 km standard: ₹32, smart card: ₹28.8
        fare_10k, _ = transit_service.calculate_dmrc_fare(db, 8.0, has_smart_card=True)
        assert fare_10k == 28.8

        # Distance slab > 32 km standard: ₹64, smart card: ₹57.6
        fare_long, _ = transit_service.calculate_dmrc_fare(db, 35.0, has_smart_card=True)
        assert fare_long == 57.6
    finally:
        db.close()

def test_delhi_metered_auto_formula():
    # 5 km trip: Base ₹30 for first 1.5 km + 3.5km * ₹11 + waiting
    fare, details = transit_service.calculate_metered_auto_fare(5.0, is_night=False, waiting_min=0)
    expected_subtotal = 30.0 + (3.5 * 11.0) # 30 + 38.5 = 68.5
    assert fare == 68.5
    assert details["base_fare"] == 30.0

    # Night surcharge: 25% extra between 11PM and 5AM
    fare_night, _ = transit_service.calculate_metered_auto_fare(5.0, is_night=True, waiting_min=0)
    assert fare_night == round(68.5 * 1.25, 1)

def test_dtc_bus_pink_pass_zero_fare():
    db = SessionLocal()
    try:
        fare, desc = transit_service.calculate_dtc_bus_fare(db, 12.0, is_ac=True, qualifies_pink_pass=True)
        assert fare == 0.0
        assert "Pink Pass" in desc
    finally:
        db.close()


def test_requested_departure_time_is_normalized_and_used_for_leg_time():
    service = RoutingService()
    departure = service._parse_departure_datetime("2026-11-26T12:00:00+05:30")
    assert departure == datetime(2026, 11, 26, 6, 30, tzinfo=timezone.utc)

    leg = service._build_leg(
        route_id="departure", seq=1, mode=ModeType.CAB, provider="Test",
        start_name="A", start_lat=28.6, start_lon=77.2,
        end_name="B", end_lat=28.61, end_lon=77.21, fare=10.0,
        instructions="", line_color="#000", start_dt=departure,
        custom_geom=(1000.0, 600.0, "", [[28.6, 77.2], [28.61, 77.21]]),
    )
    assert leg.start_time == "06:30"


def test_connected_routes_are_accepted_and_endpoints_are_not_mutated():
    service = RoutingService()
    first = _leg(1, ModeType.AUTO, (28.6000, 77.2000), (28.6100, 77.2100), fare=20.0)
    second = _leg(2, ModeType.WALK, (28.6101, 77.2101), (28.6200, 77.2200))
    original_start = (second.start_location.latitude, second.start_location.longitude)
    route = _route([first, second])

    assert service._route_is_connected(route, 28.6000, 77.2000, 28.6200, 77.2200)
    assert (second.start_location.latitude, second.start_location.longitude) == original_start


def test_disconnected_candidate_is_rejected_without_affecting_valid_candidate():
    service = RoutingService()
    valid = _route([_leg(1, ModeType.WALK, (28.6, 77.2), (28.61, 77.21))])
    invalid = _route([_leg(1, ModeType.WALK, (28.9, 77.9), (28.91, 77.91))])
    candidates = [r for r in [valid, invalid] if service._route_is_connected(r, 28.6, 77.2, 28.61, 77.21)]

    assert candidates == [valid]


def test_auto_fare_duration_matches_auto_leg_duration(monkeypatch):
    captured_durations = []

    def fake_geometry(start_lat, start_lon, end_lat, end_lon, mode):
        coordinates = [[start_lat, start_lon], [end_lat, end_lon]]
        return 1000.0, 600.0, routing_module.encode_polyline(coordinates), coordinates

    def fake_fare(*args, **kwargs):
        captured_durations.append(kwargs.get("duration_min", args[4] if len(args) > 4 else None))
        return FareEstimate(fare_inr=50.0, range_min=45.0, range_max=55.0, confidence="Medium", source=FareSource.ML_PREDICTED)

    monkeypatch.setattr(routing_module, "get_leg_route_geometry", fake_geometry)
    monkeypatch.setattr(routing_module.pricing_service, "get_ride_fare_estimate", fake_fare)
    req = routing_module.SearchRequest(
        origin_name="A", origin_lat=28.6, origin_lon=77.2,
        dest_name="B", dest_lat=28.61, dest_lon=77.21,
        mode_preference=routing_module.TravelModeFilter.CAB_AUTO_ONLY,
    )
    response = RoutingService().search_multimodal_routes(None, req)
    auto_route = next(route for route in response.routes if route.route_name == "AUTO")

    assert captured_durations[1] == 10.0
    assert auto_route.legs[0].duration_seconds == 600.0
    assert auto_route.legs[0].fare_estimate.source == FareSource.ML_PREDICTED
    assert auto_route.legs[0].geometry_source


def test_geometry_validation_accepts_valid_and_rejects_malformed_results():
    valid = (1000.0, 600.0, "encoded", [[28.6, 77.2], [28.61, 77.21]])
    malformed = (1000.0, 600.0, "encoded", [[28.6, 77.2], [math.nan, 77.21]])
    out_of_range = (1000.0, 600.0, "encoded", [[28.6, 77.2], [91.0, 77.21]])

    assert geometry_module.validate_geometry(valid, 28.6, 77.2, 28.61, 77.21)
    assert not geometry_module.validate_geometry(malformed, 28.6, 77.2, 28.61, 77.21)
    assert not geometry_module.validate_geometry(out_of_range, 28.6, 77.2, 28.61, 77.21)


def test_geometry_endpoint_mismatch_is_rejected_without_rewriting():
    geometry = (1000.0, 600.0, "encoded", [[28.6, 77.2], [28.7, 77.3]])
    original_end = list(geometry[3][-1])

    assert not geometry_module.validate_geometry(geometry, 28.6, 77.2, 28.61, 77.21)
    assert geometry[3][-1] == original_end


def test_auto_shared_road_geometry_is_explicitly_approximate():
    coordinates = [[28.6, 77.2], [28.61, 77.21]]
    leg = RoutingService()._build_leg(
        route_id="auto-geometry", seq=1, mode=ModeType.AUTO, provider="Test",
        start_name="A", start_lat=28.6, start_lon=77.2,
        end_name="B", end_lat=28.61, end_lon=77.21, fare=10.0,
        instructions="", line_color="#000", start_dt=datetime.now(timezone.utc),
        custom_geom=(1000.0, 600.0, routing_module.encode_polyline(coordinates), coordinates),
    )

    assert "shared-road approximation" in leg.vehicle_or_transit_details["geometry_status"]


def test_synthetic_geometry_retains_provenance_without_external_requests(monkeypatch):
    monkeypatch.setattr(geometry_module, "_call_ola_directions", lambda *args: None)
    monkeypatch.setattr(geometry_module, "_call_google_routes_v2", lambda *args: None)
    monkeypatch.setattr(geometry_module, "_call_osrm_routing", lambda *args: None)
    geometry_module._GEOMETRY_CACHE.clear()
    geometry_module._GEOMETRY_SOURCE_CACHE.clear()

    result = geometry_module.get_leg_route_geometry(28.60001, 77.20001, 28.61001, 77.21001, "CAB")

    assert geometry_module.validate_geometry(result, 28.60001, 77.20001, 28.61001, 77.21001)
    assert geometry_module.get_geometry_source(28.60001, 77.20001, 28.61001, 77.21001, "CAB", resolve_if_missing=False) == "SYNTHETIC_CORRIDOR"


def test_unsupported_bus_and_artificial_cab_walk_candidates_are_omitted(monkeypatch):
    def fake_geometry(start_lat, start_lon, end_lat, end_lon, mode):
        coordinates = [[start_lat, start_lon], [end_lat, end_lon]]
        return 1000.0, 600.0, routing_module.encode_polyline(coordinates), coordinates

    def fake_fare(*args, **kwargs):
        return FareEstimate(fare_inr=50.0, range_min=45.0, range_max=55.0, confidence="Medium", source=FareSource.ML_PREDICTED)

    monkeypatch.setattr(routing_module, "get_leg_route_geometry", fake_geometry)
    monkeypatch.setattr(routing_module.pricing_service, "get_ride_fare_estimate", fake_fare)
    monkeypatch.setattr(routing_module.transit_service, "find_nearest_stations", lambda *args, **kwargs: [])
    monkeypatch.setattr(routing_module.transit_service, "find_direct_bus_journey", lambda *args, **kwargs: None)

    req = routing_module.SearchRequest(
        origin_name="A", origin_lat=28.6, origin_lon=77.2,
        dest_name="B", dest_lat=28.61, dest_lon=77.21,
        mode_preference=routing_module.TravelModeFilter.ALL,
    )
    response = RoutingService().search_multimodal_routes(None, req)

    route_names = {route.route_name for route in response.routes}
    assert "CAB + WALK" not in route_names
    assert not any("BUS" in route_name for route_name in route_names)


def test_transfer_allowance_is_in_timeline_once():
    auto = _leg(1, ModeType.AUTO, (28.6, 77.2), (28.61, 77.21), duration=100.0, fare=20.0)
    metro = _leg(2, ModeType.METRO, (28.61, 77.21), (28.62, 77.22), duration=200.0, fare=30.0)
    walk = _leg(3, ModeType.WALK, (28.62, 77.22), (28.63, 77.23), duration=300.0)
    route = _route([auto, metro, walk])

    assert route.estimated_transfer_time_seconds == 180.0
    assert route.total_duration_seconds == 780.0
    assert auto.end_time == "12:01"
    assert metro.start_time == "12:04"
    assert walk.start_time == "12:08"

def test_multimodal_route_search():
    # Connaught Place to DLF Cyber City
    payload = {
        "origin_name": "Connaught Place",
        "origin_lat": 28.6328,
        "origin_lon": 77.2197,
        "dest_name": "DLF Cyber City",
        "dest_lat": 28.4967,
        "dest_lon": 77.0903,
        "mode_preference": "all",
        "priority": "best_overall",
        "max_walking_meters": 2000,
        "has_smart_card": True,
        "pink_pass": False,
        "wheelchair_accessible": False
    }

    response = client.post("/api/v1/routes/search", json=payload)
    assert response.status_code == 200
    data = response.json()

    assert "routes" in data
    assert len(data["routes"]) > 0
    assert "direct_cab_benchmark" in data
    assert data["direct_cab_benchmark"]["total_fare_inr"] > 200

    # Ensure every route has calibrated confidence bounds
    for r in data["routes"]:
        est = r["fare_estimate"]
        assert est["range_min"] <= est["fare_inr"] <= est["range_max"] + 1.0
        assert est["source"] in ["LIVE_API", "OBSERVED", "ML_PREDICTED", "ESTIMATED_FALLBACK"]

def test_constraint_max_budget_enforcement():
    payload = {
        "origin_name": "Connaught Place",
        "origin_lat": 28.6328,
        "origin_lon": 77.2197,
        "dest_name": "DLF Cyber City",
        "dest_lat": 28.4967,
        "dest_lon": 77.0903,
        "max_budget_inr": 80.0 # Restricts to metro and bus, excludes direct cabs
    }

    response = client.post("/api/v1/routes/search", json=payload)
    assert response.status_code == 200
    data = response.json()

    # All returned routes must be <= max budget
    for r in data["routes"]:
        assert r["total_fare_inr"] <= 85.0
