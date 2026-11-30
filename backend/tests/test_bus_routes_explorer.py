import time
from fastapi.testclient import TestClient

from backend.app.main import app
from backend.app.services import otd_bus_service as otd_module

client = TestClient(app)


def test_list_and_search_bus_routes():
    all_routes = client.get("/api/v1/transit/bus-routes")
    assert all_routes.status_code == 200
    items = all_routes.json()
    assert len(items) >= 10
    assert any(r["route_number"] == "505" for r in items)

    filtered = client.get("/api/v1/transit/bus-routes", params={"q": "AIIMS"})
    assert filtered.status_code == 200
    assert any(r["route_number"] == "505" for r in filtered.json())


def test_bus_route_detail_includes_stops_metro_interchanges_and_live_buses(monkeypatch):
    now = int(time.time())
    monkeypatch.setattr(
        otd_module.otd_bus_service,
        "fetch_live_bus_positions",
        lambda force_refresh=False: [
            {
                "vehicle_id": "DL51EV2567",
                "route_id": "2343",
                "trip_id": "2343_1",
                "operator_type": "DTC_EV",
                "latitude": 28.5686,
                "longitude": 77.2082,
                "speed_kmh": 22.0,
                "timestamp": now - 15,
                "age_seconds": 15,
            },
            {
                "vehicle_id": "DL51GD9999",
                "route_id": "2343",
                "trip_id": "2343_2",
                "operator_type": "CLUSTER",
                "latitude": 28.5686,
                "longitude": 77.2082,
                "speed_kmh": 18.0,
                "timestamp": now - 500,  # Stale > 180s; must be dropped
                "age_seconds": 500,
            },
        ],
    )

    resp = client.get("/api/v1/transit/bus-routes/505")
    assert resp.status_code == 200
    detail = resp.json()
    assert detail["route_number"] == "505"
    assert len(detail["stops"]) >= 8
    assert detail["stops"][0]["is_terminal"] is True
    assert any(s["bus_interchanges"] for s in detail["stops"])
    assert any(s["metro_interchange"] for s in detail["stops"])
    assert len(detail["polyline_coordinates"]) >= 2
    assert "10%" in detail["fares"]["one_delhi_qr"]
    assert len(detail["live_buses"]) == 1
    assert detail["live_buses"][0]["vehicle_id"] == "DL51EV2567"
    assert detail["live_buses"][0]["operator_type"] == "DTC_EV"

    r100 = client.get("/api/v1/transit/bus-routes/100")
    assert r100.status_code == 200
    r100_stops = r100.json()["stops"]
    assert any("185" in (s.get("bus_interchanges") or []) for s in r100_stops)


def test_unknown_bus_route_returns_404():
    resp = client.get("/api/v1/transit/bus-routes/NONEXISTENT-999")
    assert resp.status_code == 404


def test_multimodal_bus_route_includes_one_delhi_qr_and_stop_sequence():
    payload = {
        "origin_name": "Connaught Place",
        "origin_lat": 28.6328,
        "origin_lon": 77.2197,
        "dest_name": "AIIMS New Delhi",
        "dest_lat": 28.5683,
        "dest_lon": 77.2078,
        "mode_preference": "public_only",
        "priority": "cheapest",
    }
    resp = client.post("/api/v1/routes/search", json=payload)
    assert resp.status_code == 200
    routes = resp.json()["routes"]
    bus_routes = [r for r in routes if "DTC BUS" in r["route_name"]]
    assert len(bus_routes) >= 1
    bus_leg = next(leg for leg in bus_routes[0]["legs"] if leg["mode"] == "BUS")
    details = bus_leg["vehicle_or_transit_details"]
    assert details.get("bus_no") or details.get("bus_route")
    assert "boarding_stop" in details
    assert "destination_stop" in details
    assert isinstance(details.get("one_delhi_qr_fare"), float)
