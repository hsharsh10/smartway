from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.app.api.location import router
from backend.app.db.database import get_db
from backend.app.schemas.schemas import LocationSource
from backend.app.services import geocoding_service as module
from backend.app.services.ola_maps_adapter import OlaMapsAuthenticationError
from backend.app.services.ola_maps_adapter import _RedactAuthenticatedUrl
import logging


class FakeProvider:
    is_configured = True

    def __init__(self, error=None):
        self.error = error
        self.calls = 0

    def reverse_geocode(self, latlng):
        self.calls += 1
        if self.error:
            raise self.error
        return {"results": [{"formatted_address": "Test address, Delhi", "place_id": None}]}


def client():
    app = FastAPI()
    app.include_router(router, prefix="/api/v1")
    app.dependency_overrides[get_db] = lambda: None
    return TestClient(app)


def test_repeated_reverse_geocode_preserves_exact_coordinates_and_source(monkeypatch):
    module._GEOCODE_CACHE.clear()
    provider = FakeProvider()
    monkeypatch.setattr(module, "ola_maps_adapter", provider)
    http = client()
    first = http.post("/api/v1/location/reverse-geocode", json={"latitude": 28.6123411, "longitude": 77.2098711, "source": "GPS"})
    second = http.post("/api/v1/location/reverse-geocode", json={"latitude": 28.6123412, "longitude": 77.2098712, "source": "MAP_PIN"})
    assert first.status_code == second.status_code == 200
    assert second.json()["latitude"] == 28.6123412
    assert second.json()["longitude"] == 77.2098712
    assert second.json()["source"] == LocationSource.MAP_PIN.value
    assert second.json()["accuracy_meters"] is None
    assert provider.calls == 1


def test_authentication_failure_is_controlled_and_not_a_success(monkeypatch):
    module._GEOCODE_CACHE.clear()
    monkeypatch.setattr(module, "ola_maps_adapter", FakeProvider(OlaMapsAuthenticationError("secret")))
    response = client().post("/api/v1/location/reverse-geocode", json={"latitude": 28.61, "longitude": 77.21, "source": "MAP_PIN"})
    assert response.status_code == 503
    assert "secret" not in response.text


def test_http_client_log_redacts_query_key():
    record = logging.LogRecord("httpx", logging.INFO, __file__, 1, "HTTP Request: %s", ("https://example.invalid/path?lat=1&api_key=test-secret",), None)
    assert _RedactAuthenticatedUrl().filter(record)
    assert "test-secret" not in record.getMessage()
    assert "example.invalid" not in record.getMessage()
