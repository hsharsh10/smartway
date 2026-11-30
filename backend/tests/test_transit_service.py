from backend.app.models.models import TransitStation
from backend.app.services import transit_service as transit_module
from backend.app.services.dtc_gtfs import load_dtc_feed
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


def _station(station_id, name, line, sequence, lat=28.60, lon=77.20,
             interchange=False, interchange_lines=""):
    return TransitStation(
        id=station_id, name=name, line_name=line, line_color="#000000",
        latitude=lat, longitude=lon, sequence_order=sequence,
        is_interchange=interchange, interchange_lines=interchange_lines,
    )


def test_valid_same_line_connectivity_is_preserved():
    first = _station(1, "A", "Blue", 1)
    second = _station(2, "B", "Blue", 2, lat=28.61)
    service = TransitService()
    service.build_network_graph(_Db([first, second]))

    assert service.metro_graph.has_edge(1, 2)


def test_nearby_unrelated_stations_do_not_become_interchanges():
    first = _station(1, "Central North", "Blue", 1)
    second = _station(2, "Central South", "Pink", 1)
    service = TransitService()
    service.build_network_graph(_Db([first, second]))

    assert not service.metro_graph.has_edge(1, 2)


def test_similar_names_do_not_establish_connectivity():
    first = _station(1, "Rajiv Chowk", "Blue", 1)
    second = _station(2, "Rajiv Chowk East", "Pink", 1)
    service = TransitService()
    service.build_network_graph(_Db([first, second]))

    assert not service.metro_graph.has_edge(1, 2)


def test_reciprocal_explicit_interchange_metadata_is_supported():
    first = _station(1, "Central", "Blue", 1, interchange=True, interchange_lines="Pink")
    second = _station(2, "Central (Pink)", "Pink", 1, interchange=True,
                     interchange_lines="Blue")
    service = TransitService()
    service.build_network_graph(_Db([first, second]))

    assert service.metro_graph[1][2]["edge_type"] == "TRANSFER"
    assert service.metro_graph[1][2]["topology_source"] == "LOCAL_RECIPROCAL_METADATA"


def test_invalid_interchange_reference_is_ignored():
    first = _station(1, "Central", "Blue", 1, interchange=True, interchange_lines="Missing")
    second = _station(2, "Other", "Pink", 1, interchange=True, interchange_lines="Blue")
    service = TransitService()
    service.build_network_graph(_Db([first, second]))

    assert not service.metro_graph.has_edge(1, 2)


def test_missing_sequence_positions_are_not_bridged():
    first = _station(1, "A", "Blue", 1)
    third = _station(3, "C", "Blue", 3, lat=28.62)
    service = TransitService()
    service.build_network_graph(_Db([first, third]))

    assert not service.metro_graph.has_edge(1, 3)


def test_duplicate_sequence_positions_are_excluded_without_crashing():
    first = _station(1, "A", "Blue", 1)
    duplicate = _station(2, "B", "Blue", 1, lat=28.61)
    following = _station(3, "C", "Blue", 2, lat=28.62)
    service = TransitService()
    service.build_network_graph(_Db([first, duplicate, following]))

    assert 1 not in service.metro_graph
    assert 2 not in service.metro_graph
    assert 3 in service.metro_graph


def test_invalid_station_coordinates_are_excluded_and_valid_route_survives():
    first = _station(1, "A", "Blue", 1)
    second = _station(2, "B", "Blue", 2, lat=28.61)
    invalid = _station(3, "Invalid", "Red", 1, lat=91.0)
    service = TransitService()
    service.calculate_dmrc_fare = lambda *args, **kwargs: (10.0, "test")
    result = service.plan_metro_journey(_Db([first, second, invalid]), first, second)

    assert result is not None
    assert 3 not in service.metro_graph


def test_disconnected_station_path_returns_no_route():
    first = _station(1, "A", "Blue", 1)
    second = _station(2, "B", "Red", 1)
    service = TransitService()
    service.calculate_dmrc_fare = lambda *args, **kwargs: (10.0, "test")

    assert service.plan_metro_journey(_Db([first, second]), first, second) is None

def test_direct_bus_uses_same_trip_and_boarding_order(tmp_path, monkeypatch):
    files = {
        "stops.txt": (
            "stop_id,stop_name,stop_lat,stop_lon\n"
            "A,Origin,28.60,77.20\nB,Intermediate,28.61,77.21\nC,Destination,28.62,77.22\n"
        ),
        "routes.txt": "route_id,route_short_name\nR1,522\nR2,604\n",
        "trips.txt": "trip_id,route_id\nT1,R1\nT2,R2\nT3,R2\n",
        "stop_times.txt": (
            "trip_id,stop_id,stop_sequence\n"
            "T1,C,20\nT2,A,0\nT1,A,0\nT3,B,0\nT1,B,10\nT3,C,1\nT2,B,1\n"
        ),
    }
    for name, content in files.items():
        (tmp_path / name).write_text(content, encoding="utf-8")
    feed = load_dtc_feed(tmp_path)
    monkeypatch.setattr(transit_module, "load_dtc_feed", lambda: feed)
    service = TransitService()

    result = service.find_direct_bus_journey(None, 28.60, 77.20, 28.62, 77.22, max_radius_km=0.1)
    assert result["route_numbers"] == ["522"]
    assert result["origin_stop"].name == "Origin"
    assert result["destination_stop"].name == "Destination"
    assert result["intermediate_stops"] == ["Intermediate"]
    assert service.find_direct_bus_journey(
        None, 28.62, 77.22, 28.60, 77.20, max_radius_km=0.1
    ) is None
