from types import SimpleNamespace

import pytest

import backend.app.services.routing_service as routing_module
from backend.app.services.routing_service import RoutingService


def _geometry(start_lat, start_lon, end_lat, end_lon, mode):
    coordinates = [[start_lat, start_lon], [end_lat, end_lon]]
    return 1000.0, 600.0, routing_module.encode_polyline(coordinates), coordinates


def _station(station_id, name, lat, lon):
    return SimpleNamespace(
        id=station_id,
        name=name,
        latitude=lat,
        longitude=lon,
        line_name="Blue Line",
        line_color="#2563EB",
        sequence_order=station_id,
    )


def _request(mode_preference):
    return routing_module.SearchRequest(
        origin_name="Origin",
        origin_lat=28.6000,
        origin_lon=77.2000,
        dest_name="Destination",
        dest_lat=28.6100,
        dest_lon=77.2100,
        mode_preference=mode_preference,
        max_walking_meters=1500,
        max_budget_inr=600,
    )


def test_declared_station_match_does_not_hide_disconnected_geometry():
    point = lambda lat, lon: SimpleNamespace(latitude=lat, longitude=lon)
    origin, station, destination = point(28.6, 77.2), point(28.605, 77.205), point(28.61, 77.21)
    first = SimpleNamespace(start_location=origin, end_location=station,
                            decoded_coordinates=[[28.6, 77.2], [28.6046, 77.205]])
    second = SimpleNamespace(start_location=station, end_location=destination,
                             decoded_coordinates=[[28.6054, 77.205], [28.61, 77.21]])
    route = SimpleNamespace(legs=[first, second])
    assert not RoutingService._route_is_connected(route, 28.6, 77.2, 28.61, 77.21)
    second.decoded_coordinates[0] = [28.6047, 77.205]
    assert RoutingService._route_is_connected(route, 28.6, 77.2, 28.61, 77.21)


@pytest.fixture(autouse=True)
def mocked_fares(monkeypatch):
    monkeypatch.setattr(
        routing_module.pricing_service,
        "get_ride_fare_estimate",
        lambda *args, **kwargs: routing_module.FareEstimate(
            fare_inr=50.0,
            range_min=45.0,
            range_max=55.0,
            confidence="Medium",
            source=routing_module.FareSource.ESTIMATED_FALLBACK,
        ),
    )


def test_government_metered_auto_is_not_a_recommendation(monkeypatch):
    monkeypatch.setattr(routing_module, "get_leg_route_geometry", _geometry)

    response = RoutingService().search_multimodal_routes(
        None, _request(routing_module.TravelModeFilter.CAB_AUTO_ONLY)
    )

    assert response.routes
    assert all("Metered" not in route.title for route in response.routes)
    assert all(
        all(leg.provider != "Delhi Govt" for leg in route.legs)
        for route in response.routes
    )
    assert any(route.route_name == "AUTO" for route in response.routes)


def test_direct_modes_preserve_fare_provenance_and_passenger_and_budget_constraints(monkeypatch):
    monkeypatch.setattr(routing_module, "get_leg_route_geometry", _geometry)
    monkeypatch.setattr(routing_module, "get_geometry_source", lambda *args, **kwargs: "OLA_MAPS")
    request = _request(routing_module.TravelModeFilter.CAB_AUTO_ONLY)
    response = RoutingService().search_multimodal_routes(None, request)
    assert {r.route_name for r in response.routes} == {"CAB", "AUTO", "BIKE"}
    assert all(r.legs[0].geometry_source == "OLA_MAPS" for r in response.routes)
    assert all(r.legs[0].fare_estimate.source == routing_module.FareSource.ESTIMATED_FALLBACK for r in response.routes)
    request.passenger_count = 2
    assert "BIKE" not in {r.route_name for r in RoutingService().search_multimodal_routes(None, request).routes}
    request.max_budget_inr = 1
    assert RoutingService().search_multimodal_routes(None, request).routes == []


@pytest.mark.parametrize("preference,expected", [
    (routing_module.TravelModeFilter.PUBLIC_ONLY, "WALK + METRO + WALK"),
    (routing_module.TravelModeFilter.MIXED, "AUTO + METRO + WALK"),
    (routing_module.TravelModeFilter.MIXED, "WALK + METRO + AUTO"),
])
def test_valid_ola_walking_access_generates_metro_routes(monkeypatch, preference, expected):
    origin_station = _station(1, "Origin Station", 28.6010, 77.2010)
    destination_station = _station(2, "Destination Station", 28.6090, 77.2090)

    monkeypatch.setattr(routing_module, "get_leg_route_geometry", _geometry)
    monkeypatch.setattr(routing_module, "get_geometry_source", lambda *args, **kwargs: "OLA_MAPS")
    monkeypatch.setattr(
        routing_module.transit_service,
        "find_nearest_stations",
        lambda db, lat, lon, **kwargs: (
            [(origin_station, 0.1)] if lat < 28.605 else [(destination_station, 0.1)]
        ),
    )
    monkeypatch.setattr(
        routing_module.transit_service,
        "plan_metro_journey",
        lambda **kwargs: {
            "distance_km": 2.0,
            "duration_min": 8.0,
            "path_coords": [[28.6010, 77.2010], [28.6090, 77.2090]],
            "fare_inr": 20.0,
            "station_count": 2,
            "interchanges": 0,
            "interchange_stations": [],
            "line_segments": [{"line": "Blue", "stations": ["Origin Station", "Destination Station"]}],
            "estimated_in_vehicle_duration_min": 8.0,
            "estimated_internal_interchange_duration_min": 0.0,
            "duration_status": "ESTIMATED",
        },
    )

    monkeypatch.setattr(routing_module.transit_service, "find_direct_bus_journey", lambda *args, **kwargs: None)

    response = RoutingService().search_multimodal_routes(
        None, _request(preference)
    )

    assert any(route.route_name == expected for route in response.routes)


def test_synthetic_walking_access_does_not_generate_metro(monkeypatch):
    origin_station = _station(1, "Origin Station", 28.6010, 77.2010)
    destination_station = _station(2, "Destination Station", 28.6090, 77.2090)

    monkeypatch.setattr(routing_module, "get_leg_route_geometry", _geometry)
    monkeypatch.setattr(
        routing_module, "get_geometry_source", lambda *args, **kwargs: "SYNTHETIC_CORRIDOR"
    )
    monkeypatch.setattr(
        routing_module.transit_service,
        "find_nearest_stations",
        lambda db, lat, lon, **kwargs: (
            [(origin_station, 0.1)] if lat < 28.605 else [(destination_station, 0.1)]
        ),
    )
    monkeypatch.setattr(
        routing_module.transit_service,
        "plan_metro_journey",
        lambda **kwargs: {
            "distance_km": 2.0,
            "duration_min": 8.0,
            "path_coords": [[28.6010, 77.2010], [28.6090, 77.2090]],
            "fare_inr": 20.0,
            "station_count": 2,
            "interchanges": 0,
            "estimated_in_vehicle_duration_min": 8.0,
            "estimated_internal_interchange_duration_min": 0.0,
            "duration_status": "ESTIMATED",
        },
    )

    response = RoutingService().search_multimodal_routes(
        None, _request(routing_module.TravelModeFilter.PUBLIC_ONLY)
    )

    assert not any("METRO" in route.route_name for route in response.routes)


def test_direct_dtc_journey_details_are_in_the_comparison_response(monkeypatch):
    monkeypatch.setattr(routing_module, "get_leg_route_geometry", _geometry)
    monkeypatch.setattr(routing_module, "get_geometry_source", lambda *args, **kwargs: "OLA_MAPS")
    monkeypatch.setattr(routing_module.transit_service, "find_nearest_stations", lambda *args, **kwargs: [])
    monkeypatch.setattr(
        routing_module.transit_service, "find_direct_bus_journey",
        lambda *args, **kwargs: {
            "origin_stop": _station(1, "Board Here", 28.601, 77.201),
            "destination_stop": _station(2, "Alight Here", 28.609, 77.209),
            "route_numbers": ["522"],
            "intermediate_stops": ["First Stop", "Second Stop"],
        },
    )
    monkeypatch.setattr(routing_module.transit_service, "calculate_dtc_bus_fare", lambda *args, **kwargs: (15.0, "Fare"))

    response = RoutingService().search_multimodal_routes(None, _request(routing_module.TravelModeFilter.PUBLIC_ONLY))
    route = next(route for route in response.routes if route.route_name == "WALK + DTC BUS + WALK")
    details = route.legs[1].vehicle_or_transit_details
    assert details["bus_route"] == "522"
    assert details["boarding_stop"] == "Board Here"
    assert details["destination_stop"] == "Alight Here"
    assert details["intermediate_stops"] == ["First Stop", "Second Stop"]
