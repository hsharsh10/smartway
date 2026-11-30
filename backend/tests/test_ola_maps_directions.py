from dataclasses import replace

import pytest

from backend.app.config import settings
from backend.app.services import geometry_service
from backend.app.services.ola_maps_adapter import OlaMapsAdapter


class FakeOla:
    is_configured = True

    def __init__(self, payload):
        self.payload = payload
        self.calls = []

    def directions(self, *args, **kwargs):
        self.calls.append((args, kwargs))
        return self.payload


def route_payload(encoded, distance=1600, duration=240, status="OK"):
    return {
        "status": status,
        "source_from": "Ola Maps",
        "routes": [{
            "legs": [{"distance": distance, "duration": duration}],
            "overview_polyline": encoded,
        }],
    }


@pytest.fixture(autouse=True)
def clear_geometry_cache():
    geometry_service._GEOMETRY_CACHE.clear()
    geometry_service._GEOMETRY_SOURCE_CACHE.clear()


def test_directions_uses_documented_mode_mapping_and_ola_provenance(monkeypatch):
    origin = (28.6000, 77.2000)
    destination = (28.6100, 77.2100)
    encoded = geometry_service.encode_polyline([list(origin), list(destination)])
    fake = FakeOla(route_payload(encoded))
    monkeypatch.setattr(geometry_service, "ola_maps_adapter", fake)

    for requested_mode, expected_mode in (
        ("CAB", "driving"),
        ("AUTO", "auto"),
        ("BIKE", "bike"),
        ("WALK", "walking"),
    ):
        geometry_service._GEOMETRY_CACHE.clear()
        geometry_service._GEOMETRY_SOURCE_CACHE.clear()
        result = geometry_service.get_leg_route_geometry(*origin, *destination, requested_mode)
        assert result[0:2] == (1600.0, 240.0)
        assert geometry_service.get_geometry_source(*origin, *destination, requested_mode, resolve_if_missing=False) == "OLA_MAPS"
        assert fake.calls[-1][1]["mode"] == expected_mode
        assert fake.calls[-1][1]["overview"] == "full"


def test_invalid_ola_route_uses_safe_osrm_fallback(monkeypatch):
    origin = (28.6000, 77.2000)
    destination = (28.6100, 77.2100)
    fake = FakeOla(route_payload("invalid"))
    monkeypatch.setattr(geometry_service, "ola_maps_adapter", fake)
    osrm_result = (
        1500.0,
        300.0,
        geometry_service.encode_polyline([list(origin), list(destination)]),
        [list(origin), list(destination)],
    )
    monkeypatch.setattr(geometry_service, "_call_osrm_routing", lambda *args: osrm_result)

    result = geometry_service.get_leg_route_geometry(*origin, *destination, "CAB")

    assert result == osrm_result
    assert geometry_service.get_geometry_source(*origin, *destination, "CAB", resolve_if_missing=False) == "OSRM"


def test_excessive_ola_snap_uses_validated_osrm_without_rewriting(monkeypatch):
    origin, destination = (28.6, 77.2), (28.61, 77.21)
    snapped = [[28.6012, 77.2], [28.61, 77.208]]
    ola = (1600.0, 240.0, geometry_service.encode_polyline(snapped), snapped)
    points = [list(origin), list(destination)]
    osrm = (1700.0, 300.0, geometry_service.encode_polyline(points), points)
    monkeypatch.setattr(geometry_service, "_call_ola_directions", lambda *args: ola)
    monkeypatch.setattr(geometry_service, "_call_osrm_routing", lambda *args: osrm)
    assert geometry_service.get_leg_route_geometry(*origin, *destination, "CAB") == osrm
    assert geometry_service.get_geometry_source(*origin, *destination, "CAB", resolve_if_missing=False) == "OSRM"
    assert ola[3] == snapped


def test_small_provider_snap_keeps_ola_geometry_and_provenance(monkeypatch):
    origin, destination = (28.6, 77.2), (28.61, 77.21)
    snapped = [[28.6001, 77.2], [28.6099, 77.21]]
    ola = (1600.0, 240.0, geometry_service.encode_polyline(snapped), snapped)
    monkeypatch.setattr(geometry_service, "_call_ola_directions", lambda *args: ola)
    monkeypatch.setattr(geometry_service, "_call_osrm_routing", lambda *args: pytest.fail("unneeded fallback"))
    assert geometry_service.get_leg_route_geometry(*origin, *destination, "CAB") == ola
    assert geometry_service.get_geometry_source(*origin, *destination, "CAB", resolve_if_missing=False) == "OLA_MAPS"


def test_excessive_snap_without_safe_fallback_is_not_synthesized(monkeypatch):
    origin, destination = (28.6, 77.2), (28.61, 77.21)
    points = [[28.6012, 77.2], [28.61, 77.208]]
    ola = (1600.0, 240.0, geometry_service.encode_polyline(points), points)
    monkeypatch.setattr(geometry_service, "_call_ola_directions", lambda *args: ola)
    monkeypatch.setattr(geometry_service, "_call_osrm_routing", lambda *args: None)
    monkeypatch.setattr(geometry_service, "_generate_realistic_corridor", lambda *args: pytest.fail("synthetic fallback must not bridge snap gap"))
    assert geometry_service.get_leg_route_geometry(*origin, *destination, "AUTO") == ola
    assert not geometry_service.validate_geometry(ola, *origin, *destination)


def test_provider_snapped_motorized_endpoints_are_validated_without_rewriting(monkeypatch):
    origin = (28.6000, 77.2000)
    destination = (28.6100, 77.2100)
    snapped_start = (28.6011, 77.2000)
    snapped_end = (28.6100, 77.2084)
    encoded = geometry_service.encode_polyline([list(snapped_start), list(snapped_end)])
    payload = route_payload(encoded)
    payload["routes"][0]["legs"][0].update({
        "start_location": {"lat": snapped_start[0], "lng": snapped_start[1]},
        "end_location": {"lat": snapped_end[0], "lng": snapped_end[1]},
    })
    monkeypatch.setattr(geometry_service, "ola_maps_adapter", FakeOla(payload))

    result = geometry_service._call_ola_directions(*origin, *destination, "CAB")

    assert result is not None
    assert result[3][0] == list(snapped_start)
    assert result[3][-1] == list(snapped_end)
    assert (origin, destination) != (tuple(result[3][0]), tuple(result[3][-1]))


def test_provider_snapped_endpoint_fields_must_be_valid(monkeypatch):
    origin = (28.6000, 77.2000)
    destination = (28.6100, 77.2100)
    encoded = geometry_service.encode_polyline([list(origin), list(destination)])
    payload = route_payload(encoded)
    payload["routes"][0]["legs"][0]["start_location"] = {"lat": 91.0, "lng": 77.2}
    payload["routes"][0]["legs"][0]["end_location"] = {"lat": destination[0], "lng": destination[1]}
    monkeypatch.setattr(geometry_service, "ola_maps_adapter", FakeOla(payload))

    assert geometry_service._call_ola_directions(*origin, *destination, "CAB") is None


def test_unconfigured_ola_does_not_make_authenticated_request(monkeypatch):
    class Unconfigured:
        is_configured = False

        def directions(self, *args, **kwargs):
            raise AssertionError("Ola request must not be attempted")

    monkeypatch.setattr(geometry_service, "ola_maps_adapter", Unconfigured())
    monkeypatch.setattr(geometry_service, "_call_google_routes_v2", lambda *args: None)
    monkeypatch.setattr(geometry_service, "_call_osrm_routing", lambda *args: None)
    origin = (28.6000, 77.2000)
    destination = (28.6100, 77.2100)

    result = geometry_service.get_leg_route_geometry(*origin, *destination, "CAB")

    assert geometry_service.validate_geometry(result, *origin, *destination)
    assert geometry_service.get_geometry_source(*origin, *destination, "CAB", resolve_if_missing=False) == "SYNTHETIC_CORRIDOR"


def test_adapter_directions_uses_post_and_keeps_api_key_in_query_params():
    class FakeClient:
        def request(self, *args, **kwargs):
            self.call = (args, kwargs)
            return type("Response", (), {"status_code": 200, "json": lambda self: {"status": "OK"}})()

    provider_settings = replace(settings, ola_maps_api_key="test-secret-key")
    client = FakeClient()
    adapter = OlaMapsAdapter(provider_settings, client)
    adapter.directions("28.6,77.2", "28.61,77.21", mode="driving")

    assert client.call[0][0] == "POST"
    assert client.call[0][1].endswith("/routing/v1/directions")
    assert client.call[1]["params"]["api_key"] == "test-secret-key"
    assert "Authorization" not in client.call[1]["headers"]
