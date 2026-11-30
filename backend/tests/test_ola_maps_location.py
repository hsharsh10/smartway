from dataclasses import replace

import httpx
import pytest
from fastapi.testclient import TestClient

from backend.app.config import settings
from backend.app.main import app
from backend.app.services import geocoding_service as geocoding_module
from backend.app.services.ola_maps_adapter import (
    OlaMapsAdapter,
    OlaMapsAuthenticationError,
    OlaMapsHTTPError,
    OlaMapsTimeoutError,
)


class FakeClient:
    def __init__(self, payload=None, error=None):
        self.payload = payload
        self.error = error
        self.calls = []

    def request(self, *args, **kwargs):
        self.calls.append((args, kwargs))
        if self.error:
            raise self.error
        return httpx.Response(200, json=self.payload)


class FakeOla:
    is_configured = True

    def __init__(self, autocomplete=None, details=None, reverse=None, geocode=None, error=None):
        self.autocomplete_payload = autocomplete
        self.details_payload = details
        self.reverse_payload = reverse
        self.geocode_payload = geocode
        self.error = error
        self.calls = []

    def autocomplete(self, *args, **kwargs):
        self.calls.append(("autocomplete", args, kwargs))
        if self.error:
            raise self.error
        return self.autocomplete_payload

    def place_details(self, *args, **kwargs):
        self.calls.append(("details", args, kwargs))
        return self.details_payload

    def reverse_geocode(self, *args, **kwargs):
        self.calls.append(("reverse", args, kwargs))
        if self.error:
            raise self.error
        return self.reverse_payload

    def geocode(self, *args, **kwargs):
        self.calls.append(("geocode", args, kwargs))
        if self.error:
            raise self.error
        return self.geocode_payload


def configured():
    return replace(settings, ola_maps_api_key="test-secret-key")


@pytest.fixture(autouse=True)
def clear_location_caches():
    geocoding_module._GEOCODE_CACHE.clear()
    geocoding_module._AUTOCOMPLETE_CACHE.clear()


def test_successful_autocomplete_and_location_bias(monkeypatch):
    fake = FakeOla(autocomplete={
        "predictions": [{
            "description": "Connaught Place, New Delhi",
            "place_id": "ola-platform:1",
            "geometry": {"location": {"lat": 28.6328, "lng": 77.2197}},
        }]
    })
    monkeypatch.setattr(geocoding_module, "ola_maps_adapter", fake)

    results = geocoding_module.GeocodingService().autocomplete_search(
        "Connaught", lat=28.63, lon=77.21, db=None
    )

    assert len(results) == 1
    assert results[0].place_id == "ola-platform:1"
    assert fake.calls[0][2]["location"] == "28.63,77.21"


def test_empty_autocomplete_preserves_empty_result(monkeypatch):
    fake = FakeOla(autocomplete={"predictions": []})
    monkeypatch.setattr(geocoding_module, "ola_maps_adapter", fake)

    def no_fallback(request, timeout):
        class EmptyResponse:
            def __enter__(self): return self
            def __exit__(self, *args): return None
            def read(self): return b'{"features": []}' if "photon" in request.full_url else b"[]"
        return EmptyResponse()

    monkeypatch.setattr(geocoding_module.urllib.request, "urlopen", no_fallback)
    assert geocoding_module.GeocodingService().autocomplete_search("unknown", db=None) == []


def test_place_details_resolves_missing_autocomplete_coordinates(monkeypatch):
    fake = FakeOla(
        autocomplete={"predictions": [{"description": "Place", "place_id": "ola-platform:2"}]},
        details={"result": {
            "formatted_address": "Place, Delhi",
            "place_id": "ola-platform:2",
            "geometry": {"location": {"lat": 28.6, "lng": 77.2}},
        }},
    )
    monkeypatch.setattr(geocoding_module, "ola_maps_adapter", fake)

    results = geocoding_module.GeocodingService().autocomplete_search("Place", db=None)

    assert results[0].latitude == 28.6
    assert [call[0] for call in fake.calls] == ["autocomplete", "details"]


def test_invalid_coordinates_are_rejected_without_provider_call(monkeypatch):
    fake = FakeOla()
    monkeypatch.setattr(geocoding_module, "ola_maps_adapter", fake)
    service = geocoding_module.GeocodingService()

    with pytest.raises(ValueError, match="finite"):
        service.reverse_geocode(float("nan"), 77.2)
    assert fake.calls == []
    assert service.autocomplete_search("place", lat=91.0, lon=77.2) == []


def test_reverse_geocode_preserves_selected_coordinates(monkeypatch):
    fake = FakeOla(reverse={"results": [{"formatted_address": "Selected address, Delhi"}]})
    monkeypatch.setattr(geocoding_module, "ola_maps_adapter", fake)

    result = geocoding_module.GeocodingService().reverse_geocode(28.612345, 77.209876)

    assert result.latitude == 28.612345
    assert result.longitude == 77.209876
    assert result.formatted_address == "Selected address, Delhi"
    assert result.accuracy_meters is None


def test_forward_geocode(monkeypatch):
    fake = FakeOla(geocode={"results": [{
        "formatted_address": "Taj Mahal, Agra",
        "place_id": "ola-platform:3",
        "geometry": {"location": {"lat": 27.1751, "lng": 78.0421}},
    }]})
    monkeypatch.setattr(geocoding_module, "ola_maps_adapter", fake)

    results = geocoding_module.GeocodingService().geocode_address("Taj Mahal")
    assert results[0].latitude == 27.1751
    assert results[0].longitude == 78.0421
    assert results[0].source.value == "MANUAL_ADDRESS"


def test_valid_non_google_reverse_fallback(monkeypatch):
    fake = FakeOla(error=OlaMapsHTTPError("provider unavailable"))
    monkeypatch.setattr(geocoding_module, "ola_maps_adapter", fake)

    class FallbackResponse:
        def __enter__(self): return self
        def __exit__(self, *args): return None
        def read(self): return b'{"display_name":"Fallback address","address":{}}'

    monkeypatch.setattr(geocoding_module.urllib.request, "urlopen", lambda *args, **kwargs: FallbackResponse())
    result = geocoding_module.GeocodingService().reverse_geocode(28.6, 77.2)
    assert result.formatted_address == "Fallback address"
    assert result.latitude == 28.6 and result.longitude == 77.2


def test_existing_location_api_compatibility(monkeypatch):
    fake = FakeOla(autocomplete={"predictions": [{
        "description": "Delhi",
        "place_id": "ola-platform:4",
        "geometry": {"location": {"lat": 28.6, "lng": 77.2}},
    }]})
    monkeypatch.setattr(geocoding_module, "ola_maps_adapter", fake)
    response = TestClient(app).get("/api/v1/location/autocomplete", params={"q": "Delhi"})
    assert response.status_code == 200
    assert response.json()[0]["place_id"] == "ola-platform:4"


def test_adapter_timeout_and_authentication_failures_are_safe():
    timeout_adapter = OlaMapsAdapter(configured(), FakeClient(error=httpx.ReadTimeout("secret")))
    with pytest.raises(OlaMapsTimeoutError) as timeout_error:
        timeout_adapter.autocomplete("x")
    assert "test-secret-key" not in str(timeout_error.value)

    auth_adapter = OlaMapsAdapter(
        configured(),
        type("AuthClient", (), {"request": lambda self, *args, **kwargs: httpx.Response(401)})(),
    )
    with pytest.raises(OlaMapsAuthenticationError) as auth_error:
        auth_adapter.autocomplete("x")
    assert "test-secret-key" not in str(auth_error.value)
