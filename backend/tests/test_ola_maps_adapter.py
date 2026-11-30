from dataclasses import replace

import httpx
import pytest

from backend.app.config import settings
from backend.app.services.ola_maps_adapter import (
    OlaMapsAdapter,
    OlaMapsAuthenticationError,
    OlaMapsRateLimitError,
    OlaMapsResponseError,
    OlaMapsTimeoutError,
)


class FakeClient:
    def __init__(self, response=None, error=None):
        self.response = response
        self.error = error
        self.calls = []

    def request(self, *args, **kwargs):
        self.calls.append((args, kwargs))
        if self.error:
            raise self.error
        return self.response


def configured(**overrides):
    return replace(
        settings,
        ola_maps_api_key="test-secret-key",
        ola_maps_base_url="https://api.olamaps.io",
        **overrides,
    )


def response(status_code=200, json_value=None):
    return httpx.Response(status_code, json=json_value)


def test_missing_credentials_skips_http_call():
    client = FakeClient(response(200, {"ok": True}))
    adapter = OlaMapsAdapter(replace(settings, ola_maps_api_key=""), client)

    assert adapter.request_json("GET", "/v1/test") is None
    assert client.calls == []


def test_success_is_returned_and_cached():
    client = FakeClient(response(200, {"places": []}))
    adapter = OlaMapsAdapter(configured(), client)

    assert adapter.request_json("GET", "/v1/test") == {"places": []}
    assert adapter.request_json("GET", "/v1/test") == {"places": []}
    assert len(client.calls) == 1
    headers = client.calls[0][1]["headers"]
    assert "Authorization" not in headers
    assert client.calls[0][1]["params"]["api_key"] == "test-secret-key"
    assert client.calls[0][1]["timeout"] == settings.provider_timeout_seconds
    assert "test-secret-key" not in repr(adapter._cache)


def test_documented_location_endpoint_methods_use_documented_paths():
    client = FakeClient(response(200, {"status": "OK"}))
    adapter = OlaMapsAdapter(configured(), client)

    adapter.autocomplete("kempe", location="19.2,72.9")
    adapter.place_details("ola-platform:123")
    adapter.reverse_geocode("12.9,77.6")
    adapter.geocode("Taj Mahal")

    assert [call[0][1] for call in client.calls] == [
        "https://api.olamaps.io/places/v1/autocomplete",
        "https://api.olamaps.io/places/v1/details",
        "https://api.olamaps.io/places/v1/reverse-geocode",
        "https://api.olamaps.io/places/v1/geocode",
    ]
    assert all(call[1]["params"]["api_key"] == "test-secret-key" for call in client.calls)


def test_authentication_failure_is_not_retried_or_redacted():
    client = FakeClient(response(401, {"error": "unauthorized"}))
    adapter = OlaMapsAdapter(configured(), client)

    with pytest.raises(OlaMapsAuthenticationError) as exc_info:
        adapter.request_json("GET", "/v1/test")

    assert len(client.calls) == 1
    assert "test-secret-key" not in str(exc_info.value)


def test_timeout_is_safe():
    client = FakeClient(error=httpx.ReadTimeout("network timeout"))
    adapter = OlaMapsAdapter(configured(), client)

    with pytest.raises(OlaMapsTimeoutError, match="timed out"):
        adapter.request_json("GET", "/v1/test")


def test_malformed_response_is_rejected():
    class MalformedResponse:
        status_code = 200

        @staticmethod
        def json():
            raise ValueError("not json")

    adapter = OlaMapsAdapter(configured(), FakeClient(MalformedResponse()))

    with pytest.raises(OlaMapsResponseError, match="malformed JSON"):
        adapter.request_json("GET", "/v1/test")


def test_provider_rate_limit_is_enforced_without_retry():
    client = FakeClient(response(200, {"ok": True}))
    adapter = OlaMapsAdapter(configured(provider_rate_limit_per_minute=1), client)

    adapter.request_json("GET", "/v1/first", cache=False)
    with pytest.raises(OlaMapsRateLimitError):
        adapter.request_json("GET", "/v1/second", cache=False)
    assert len(client.calls) == 1


def test_provider_rate_limit_response_is_not_retried():
    client = FakeClient(response(429, {"error": "too many requests"}))
    adapter = OlaMapsAdapter(configured(), client)

    with pytest.raises(OlaMapsRateLimitError):
        adapter.request_json("GET", "/v1/test", cache=False)
    assert len(client.calls) == 1


def test_cache_remains_bounded():
    client = FakeClient(response(200, {"ok": True}))
    adapter = OlaMapsAdapter(configured(provider_rate_limit_per_minute=1000), client)

    for index in range(adapter._MAX_CACHE_ENTRIES + 5):
        adapter.request_json("GET", f"/v1/test/{index}")

    assert len(adapter._cache) == adapter._MAX_CACHE_ENTRIES
