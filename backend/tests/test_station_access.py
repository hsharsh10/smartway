from backend.app.models.models import TransitStation
from backend.app.schemas.schemas import FareEstimate, FareSource, LocationInfo, ModeType, RoutePriority
from backend.app.services.routing_service import RoutingService
import backend.app.services.routing_service as routing_module
from backend.app.services.transit_service import TransitService


class _Query:
    def __init__(self, rows):
        self.rows = rows

    def all(self):
        return list(self.rows)


class _Db:
    def __init__(self, stations):
        self.stations = stations

    def query(self, model):
        return _Query(self.stations)


def _station(station_id, line, sequence, lat, lon):
    return TransitStation(
        id=station_id, name=f"Station {station_id}", line_name=line,
        line_color="#000000", latitude=lat, longitude=lon,
        sequence_order=sequence, is_interchange=False, interchange_lines="",
    )


def test_station_candidates_are_bounded_deterministic_and_graph_validated():
    stations = [
        _station(1, "Blue", 1, 28.6000, 77.2000),
        _station(2, "Blue", 2, 28.6010, 77.2010),
        _station(3, "Blue", 3, 28.6020, 77.2020),
        _station(4, "Red", 1, 91.0, 77.2030),
    ]
    service = TransitService()
    candidates = service.find_nearest_stations(_Db(stations), 28.6000, 77.2000, limit=3)

    assert [station.id for station, _ in candidates] == [1, 2, 3]


def test_fastest_selection_uses_complete_route_duration():
    def leg(route_id, duration):
        return routing_module.RouteLeg(
            leg_id=route_id, sequence=1, mode=ModeType.WALK, provider="Test",
            start_location=LocationInfo(name="A", latitude=28.6, longitude=77.2),
            end_location=LocationInfo(name="B", latitude=28.61, longitude=77.21),
            distance_meters=duration, duration_seconds=duration, fare=0.0,
            start_time="12:00", end_time="12:01", encoded_polyline="x",
            decoded_coordinates=[[28.6, 77.2], [28.61, 77.21]],
            vehicle_or_transit_details={}, geometry_source="OSRM",
        )

    service = RoutingService()
    near_but_slow = service._assemble_route(
        "near", "Near", "NEAR", "TEST", [], [leg("near", 900.0)], None, 100.0
    )
    farther_but_fast = service._assemble_route(
        "far", "Far", "FAR", "TEST", [], [leg("far", 500.0)], None, 100.0
    )

    ranked = service._score_routes([near_but_slow, farther_but_fast], RoutePriority.FASTEST)
    assert ranked[0].route_name == "FAR"


def test_routed_walking_distance_is_used_for_access_limit(monkeypatch):
    coordinates = [[28.6, 77.2], [28.61, 77.21]]
    geometry = (2500.0, 1200.0, "encoded", coordinates)
    monkeypatch.setattr(routing_module, "get_leg_route_geometry", lambda *args: geometry)
    monkeypatch.setattr(routing_module, "get_geometry_source", lambda *args, **kwargs: "OSRM")

    result = RoutingService._get_access_geometry_within_limit(
        {}, 28.6, 77.2, 28.61, 77.21, "WALK", 2200.0
    )
    assert result is None


def test_valid_provider_access_geometry_is_preserved(monkeypatch):
    coordinates = [[28.6, 77.2], [28.61, 77.21]]
    geometry = (1000.0, 600.0, "encoded", coordinates)
    monkeypatch.setattr(routing_module, "get_leg_route_geometry", lambda *args: geometry)
    monkeypatch.setattr(routing_module, "get_geometry_source", lambda *args, **kwargs: "OSRM")

    result = RoutingService._get_access_geometry_within_limit(
        {}, 28.6, 77.2, 28.61, 77.21, "WALK", 2200.0
    )
    assert result == geometry


def test_synthetic_access_geometry_is_not_presented_as_validated(monkeypatch):
    coordinates = [[28.6, 77.2], [28.61, 77.21]]
    geometry = (1000.0, 600.0, "encoded", coordinates)
    monkeypatch.setattr(routing_module, "get_leg_route_geometry", lambda *args: geometry)
    monkeypatch.setattr(routing_module, "get_geometry_source", lambda *args, **kwargs: "SYNTHETIC_CORRIDOR")

    result = RoutingService._get_valid_access_geometry(
        {}, 28.6, 77.2, 28.61, 77.21, "WALK"
    )
    assert result is None


def test_identical_access_requests_are_cached(monkeypatch):
    calls = []
    coordinates = [[28.6, 77.2], [28.61, 77.21]]
    geometry = (1000.0, 600.0, "encoded", coordinates)

    def fake_geometry(*args):
        calls.append(args)
        return geometry

    monkeypatch.setattr(routing_module, "get_leg_route_geometry", fake_geometry)
    monkeypatch.setattr(routing_module, "get_geometry_source", lambda *args, **kwargs: "OSRM")

    cache = {}
    first = RoutingService._get_valid_access_geometry(cache, 28.6, 77.2, 28.61, 77.21, "WALK")
    second = RoutingService._get_valid_access_geometry(cache, 28.6, 77.2, 28.61, 77.21, "WALK")

    assert first == second == geometry
    assert len(calls) == 1


def test_transfer_components_are_not_added_twice():
    service = RoutingService()
    metro = routing_module.RouteLeg(
        leg_id="metro", sequence=2, mode=ModeType.METRO, provider="DMRC",
        start_location=LocationInfo(name="A", latitude=28.6, longitude=77.2),
        end_location=LocationInfo(name="B", latitude=28.61, longitude=77.21),
        distance_meters=1000.0, duration_seconds=600.0, fare=30.0,
        start_time="12:00", end_time="12:01", encoded_polyline="x",
        decoded_coordinates=[[28.6, 77.2], [28.61, 77.21]],
        vehicle_or_transit_details={"interchanges": 1}, geometry_source="OSRM",
        fare_estimate=FareEstimate(
            fare_inr=30.0, range_min=30.0, range_max=30.0,
            confidence="High", source=FareSource.ESTIMATED_FALLBACK,
        ),
    )
    walk = routing_module.RouteLeg(
        leg_id="walk", sequence=1, mode=ModeType.WALK, provider="Walking",
        start_location=LocationInfo(name="A", latitude=28.6, longitude=77.2),
        end_location=LocationInfo(name="B", latitude=28.61, longitude=77.21),
        distance_meters=100.0, duration_seconds=100.0, fare=0.0,
        start_time="12:00", end_time="12:01", encoded_polyline="x",
        decoded_coordinates=[[28.6, 77.2], [28.61, 77.21]],
        vehicle_or_transit_details={}, geometry_source="OSRM",
    )

    route = service._assemble_route("route", "Route", "ROUTE", "TEST", [], [walk, metro], None, 100.0)

    assert route.total_duration_seconds == 700.0
    assert route.estimated_internal_interchange_time_seconds == 180.0
    assert route.estimated_external_transfer_time_seconds == 0.0
