from backend.app.models.models import TransitStation
from backend.app.schemas.schemas import FareEstimate, FareSource, LocationInfo, ModeType, RouteLeg
from backend.app.services.routing_service import RoutingService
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


def _station(station_id, name, line, sequence, lat, lon,
             interchange=False, interchange_lines=""):
    return TransitStation(
        id=station_id, name=name, line_name=line, line_color="#000000",
        latitude=lat, longitude=lon, sequence_order=sequence,
        is_interchange=interchange, interchange_lines=interchange_lines,
    )


def _metro_fixture(interchanges=1):
    stations = [
        _station(1, "A1", "Blue", 1, 28.6000, 77.2000),
        _station(2, "A2", "Blue", 2, 28.6100, 77.2100,
                 interchanges >= 1, "Pink" if interchanges >= 1 else ""),
        _station(3, "B1", "Pink", 1, 28.6100, 77.2100,
                 interchanges >= 1, "Blue" if interchanges >= 1 else ""),
        _station(4, "B2", "Pink", 2, 28.6200, 77.2200,
                 interchanges >= 2, "Green" if interchanges >= 2 else ""),
    ]
    if interchanges >= 2:
        stations.extend([
            _station(5, "C1", "Green", 1, 28.6200, 77.2200,
                     True, "Pink"),
            _station(6, "C2", "Green", 2, 28.6300, 77.2300),
        ])
    return stations


def _plan(stations, start_id, end_id):
    service = TransitService()
    service.calculate_dmrc_fare = lambda *args, **kwargs: (10.0, "test")
    by_id = {station.id: station for station in stations}
    return service.plan_metro_journey(_Db(stations), by_id[start_id], by_id[end_id])


def test_same_line_metro_duration_has_no_internal_interchange():
    result = _plan([
        _station(1, "A", "Blue", 1, 28.60, 77.20),
        _station(2, "B", "Blue", 2, 28.61, 77.21),
    ], 1, 2)

    assert result["interchanges"] == 0
    assert result["estimated_internal_interchange_duration_min"] == 0.0
    assert result["duration_min"] == result["estimated_in_vehicle_duration_min"]


def test_one_interchange_duration_is_owned_by_transit_service():
    result = _plan(_metro_fixture(1), 1, 4)

    assert result["interchanges"] == 1
    assert result["estimated_internal_interchange_duration_min"] == 4.0
    assert result["duration_min"] == round(
        result["estimated_in_vehicle_duration_min"] + 4.0, 1
    )


def test_multiple_interchanges_are_counted_once_in_metro_duration():
    result = _plan(_metro_fixture(2), 1, 6)

    assert result["interchanges"] == 2
    assert result["estimated_internal_interchange_duration_min"] == 8.0
    assert result["duration_min"] == round(
        result["estimated_in_vehicle_duration_min"] + 8.0, 1
    )


def _leg(seq, mode, start, end, duration, fare=0.0, details=None):
    return RouteLeg(
        leg_id=f"duration_{seq}", sequence=seq, mode=mode, provider="Test",
        start_location=LocationInfo(name=f"start-{seq}", latitude=start[0], longitude=start[1]),
        end_location=LocationInfo(name=f"end-{seq}", latitude=end[0], longitude=end[1]),
        distance_meters=100.0, duration_seconds=duration, fare=fare,
        start_time="12:00", end_time="12:01", encoded_polyline="",
        decoded_coordinates=[list(start), list(end)],
        vehicle_or_transit_details=details or {}, geometry_source="TEST",
        fare_estimate=FareEstimate(
            fare_inr=fare, range_min=fare, range_max=fare,
            confidence="High", source=FareSource.ESTIMATED_FALLBACK,
        ) if fare else None,
    )


def _route(legs):
    return RoutingService()._assemble_route(
        route_id="duration-route", title="Duration", route_name="DURATION",
        category_tag="TEST", summary_badges=[], legs=legs,
        fare_estimate=None, direct_cab_fare=100.0,
    )


def _metro_leg(seq=2, duration=600.0, interchanges=1):
    return _leg(
        seq, ModeType.METRO, (28.61, 77.21), (28.62, 77.22), duration,
        fare=30.0,
        details={
            "interchanges": interchanges,
            "estimated_in_vehicle_duration_seconds": duration - (240.0 * interchanges),
            "estimated_internal_interchange_duration_seconds": 240.0 * interchanges,
        },
    )


def test_walk_metro_walk_counts_internal_interchange_once():
    route = _route([
        _leg(1, ModeType.WALK, (28.60, 77.20), (28.61, 77.21), 100.0),
        _metro_leg(),
        _leg(3, ModeType.WALK, (28.62, 77.22), (28.63, 77.23), 200.0),
    ])

    assert route.total_duration_seconds == 900.0
    assert route.estimated_internal_interchange_time_seconds == 180.0
    assert route.estimated_external_transfer_time_seconds == 0.0
    assert route.legs[2].start_time == "12:11"


def test_auto_metro_walk_keeps_external_transfer_separate():
    route = _route([
        _leg(1, ModeType.AUTO, (28.60, 77.20), (28.61, 77.21), 100.0, fare=20.0),
        _metro_leg(),
        _leg(3, ModeType.WALK, (28.62, 77.22), (28.63, 77.23), 200.0),
    ])

    assert route.total_duration_seconds == 1080.0
    assert route.estimated_external_transfer_time_seconds == 180.0
    assert route.estimated_internal_interchange_time_seconds == 180.0
    assert route.legs[1].start_time == "12:04"
    assert route.legs[2].start_time == "12:14"


def test_walk_metro_auto_keeps_external_transfer_at_metro_exit():
    route = _route([
        _leg(1, ModeType.WALK, (28.60, 77.20), (28.61, 77.21), 100.0),
        _metro_leg(),
        _leg(3, ModeType.AUTO, (28.62, 77.22), (28.63, 77.23), 100.0, fare=20.0),
    ])

    assert route.total_duration_seconds == 980.0
    assert route.estimated_external_transfer_time_seconds == 180.0
    assert route.legs[2].start_time == "12:14"
