import networkx as nx
from fastapi.testclient import TestClient

from backend.app.db.database import SessionLocal
from backend.app.main import app
from backend.app.models.models import TransitStation
from backend.app.schemas.schemas import FareEstimate, FareSource, SearchRequest, TravelModeFilter
from backend.app.services import routing_service as routing_module
from backend.app.services.routing_service import RoutingService
from backend.app.services.transit_service import TransitService

client = TestClient(app)


def test_list_and_search_metro_routes():
    resp = client.get("/api/v1/transit/metro-routes")
    assert resp.status_code == 200
    items = resp.json()
    assert len(items) == 15
    line_names = {item["line_name"] for item in items}
    assert {"Red", "Yellow", "Blue", "Pink", "Pink-North", "Magenta", "Violet", "Green", "Grey", "Airport Express", "Aqua", "Rapid Metro"}.issubset(line_names)

    by_station = client.get("/api/v1/transit/metro-routes", params={"q": "Rohini West"})
    assert by_station.status_code == 200
    assert any(item["line_name"] == "Red" for item in by_station.json())

    by_civil = client.get("/api/v1/transit/metro-routes", params={"q": "Civil Lines"})
    assert by_civil.status_code == 200
    assert any(item["line_name"] == "Yellow" for item in by_civil.json())


def test_metro_route_detail_includes_stations_interchanges_and_fares():
    resp = client.get("/api/v1/transit/metro-routes/Red")
    assert resp.status_code == 200
    detail = resp.json()
    assert detail["line_code"] == "1"
    assert detail["line_name"] == "Red"
    assert len(detail["stations"]) == 29
    assert detail["stations"][0]["is_terminal"] is True
    assert detail["stations"][-1]["is_terminal"] is True
    assert len(detail["polyline_coordinates"]) == 29
    assert "₹11" in detail["fares"]["standard_slabs"]

    kg = next(st for st in detail["stations"] if st["name"] == "Kashmere Gate")
    interchange_names = {item["line_name"] for item in kg["interchanges"]}
    assert {"Yellow", "Violet"}.issubset(interchange_names)

    blue_resp = client.get("/api/v1/transit/metro-routes/Blue")
    assert blue_resp.status_code == 200
    noida_52 = next(st for st in blue_resp.json()["stations"] if st["name"] == "Noida Sector 52")
    assert any(w["line_name"] == "Aqua" for w in noida_52["walkway_interchanges"])


def test_metro_network_map_and_unknown_line():
    net_resp = client.get("/api/v1/transit/metro-routes/network")
    assert net_resp.status_code == 200
    network = net_resp.json()
    assert network["total_lines"] == 15
    assert network["total_stations"] == 306
    assert len(network["interchange_hubs"]) >= 25

    missing = client.get("/api/v1/transit/metro-routes/NONEXISTENT-LINE")
    assert missing.status_code == 404


def test_seeded_metro_graph_connects_all_dmrc_lines_and_civil_lines_to_rohini():
    db = SessionLocal()
    try:
        service = TransitService()
        service.build_network_graph(db)
        assert service.metro_graph.number_of_nodes() == 306
        components = list(nx.connected_components(service.metro_graph))
        assert len(components) == 2

        cl = db.query(TransitStation).filter(TransitStation.name == "Civil Lines").first()
        rw = db.query(TransitStation).filter(TransitStation.name == "Rohini West").first()
        assert cl is not None and rw is not None
        journey = service.plan_metro_journey(db, cl, rw)
        assert journey is not None
        assert "Kashmere Gate" in journey["interchange_stations"]
    finally:
        db.close()


def test_civil_lines_to_rohini_sector_3_generates_metro_routes(monkeypatch):
    def fake_geom(slat, slon, dlat, dlon, mode):
        coords = [[slat, slon], [dlat, dlon]]
        return 1200.0, 720.0, routing_module.encode_polyline(coords), coords

    monkeypatch.setattr(routing_module, "get_leg_route_geometry", fake_geom)
    monkeypatch.setattr(routing_module, "get_geometry_source", lambda *args, **kwargs: "OLA_MAPS")
    monkeypatch.setattr(
        routing_module.pricing_service,
        "get_ride_fare_estimate",
        lambda *args, **kwargs: FareEstimate(
            fare_inr=45.0, range_min=40.0, range_max=50.0,
            confidence="Medium", source=FareSource.ESTIMATED_FALLBACK,
        ),
    )
    db = SessionLocal()
    try:
        req = SearchRequest(
            origin_name="Civil Lines, Delhi",
            origin_lat=28.7399,
            origin_lon=77.1974,
            dest_name="Community Center, Sector 3, Rohini",
            dest_lat=28.70346,
            dest_lon=77.10648,
            mode_preference=TravelModeFilter.ALL,
            max_walking_meters=1500,
        )
        res = RoutingService().search_multimodal_routes(db, req)
        metro_routes = [r for r in res.routes if any(l.mode.value == "METRO" for l in r.legs)]
        assert len(metro_routes) >= 1
    finally:
        db.close()
