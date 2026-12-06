"""Bounded, authenticated Ola Maps location API adapter."""

from __future__ import annotations

from collections import OrderedDict, deque
from copy import deepcopy
from dataclasses import dataclass
import logging
import re
import threading
import time
from typing import Any, Deque, Mapping, Optional

import httpx

from backend.app.config import ProviderSettings, settings


logger = logging.getLogger("smartway.ola_maps")


class _RedactAuthenticatedUrl(logging.Filter):
    """Prevent HTTP client diagnostics from logging API-key query values."""

    def filter(self, record: logging.LogRecord) -> bool:
        message = record.getMessage()
        redacted = re.sub(r"(?i)https?://[^\s'\"\\]*api_key(?:=|%3d)[^\s'\"\\]*", "[REDACTED PROVIDER URL]", message)
        redacted = re.sub(r"(?i)(api_key(?:=|%3d))[^\s&'\"\\]+", r"\1[REDACTED]", redacted)
        if redacted != message:
            record.msg = redacted
            record.args = ()
        return True


for _logger_name in ("httpx", "httpcore"):
    _client_logger = logging.getLogger(_logger_name)
    if not any(isinstance(item, _RedactAuthenticatedUrl) for item in _client_logger.filters):
        _client_logger.addFilter(_RedactAuthenticatedUrl())


class OlaMapsError(Exception):
    """Base class for safe, provider-specific adapter errors."""


class OlaMapsAuthenticationError(OlaMapsError):
    """The provider rejected the configured credentials."""


class OlaMapsTimeoutError(OlaMapsError):
    """The provider did not respond within the configured timeout."""


class OlaMapsRateLimitError(OlaMapsError):
    """The local or provider rate limit was reached."""


class OlaMapsHTTPError(OlaMapsError):
    """The provider returned an unsuccessful, non-authentication response."""


class OlaMapsResponseError(OlaMapsError):
    """The provider response was not valid JSON."""


@dataclass(frozen=True)
class _CacheEntry:
    expires_at: float
    value: Any


class OlaMapsAdapter:
    """Reusable authenticated request interface for future Ola integrations."""

    _MAX_CACHE_ENTRIES = 128

    def __init__(
        self,
        provider_settings: ProviderSettings = settings,
        client: Optional[httpx.Client] = None,
    ) -> None:
        self._settings = provider_settings
        self._client = client or httpx.Client()
        self._owns_client = client is None
        self._cache: "OrderedDict[str, _CacheEntry]" = OrderedDict()
        self._request_times: Deque[float] = deque()
        self._lock = threading.RLock()

    @property
    def is_configured(self) -> bool:
        return bool(self._settings.ola_maps_enabled and self._settings.ola_maps_api_key)

    def close(self) -> None:
        if self._owns_client:
            self._client.close()

    def __enter__(self) -> "OlaMapsAdapter":
        return self

    def __exit__(self, *_: Any) -> None:
        self.close()

    def request_json(
        self,
        method: str,
        path: str,
        *,
        params: Optional[Mapping[str, Any]] = None,
        json_body: Any = None,
        cache: bool = True,
    ) -> Optional[Any]:
        """Make one safe JSON request using a relative documented API path.

        A missing/disabled credential returns ``None`` without making a request.
        Successful JSON values are cached briefly; errors are never cached.
        """
        if not self.is_configured:
            return None

        normalized_method = method.upper().strip()
        normalized_path = self._normalize_path(path)
        cache_key = self._cache_key(normalized_method, normalized_path, params, json_body)
        now = time.monotonic()

        if cache:
            with self._lock:
                entry = self._cache.get(cache_key)
                if entry and entry.expires_at > now:
                    self._cache.move_to_end(cache_key)
                    return deepcopy(entry.value)
                if entry:
                    self._cache.pop(cache_key, None)

        self._take_rate_limit_slot(now)
        url = f"{self._settings.ola_maps_base_url}{normalized_path}"
        request_params = dict(params or {})
        request_params["api_key"] = self._settings.ola_maps_api_key
        headers = {"Accept": "application/json"}

        try:
            response = self._client.request(
                normalized_method,
                url,
                headers=headers,
                params=request_params,
                json=json_body,
                timeout=self._settings.provider_timeout_seconds,
            )
        except httpx.TimeoutException as exc:
            raise OlaMapsTimeoutError("Ola Maps request timed out") from exc
        except httpx.RequestError as exc:
            raise OlaMapsHTTPError("Ola Maps request failed") from exc

        status_code = response.status_code
        if status_code in (401, 403):
            raise OlaMapsAuthenticationError("Ola Maps authentication failed")
        if status_code == 429:
            raise OlaMapsRateLimitError("Ola Maps rate limit reached")
        if status_code >= 400:
            raise OlaMapsHTTPError(f"Ola Maps returned HTTP {status_code}")

        try:
            value = response.json()
        except (ValueError, TypeError) as exc:
            raise OlaMapsResponseError("Ola Maps returned malformed JSON") from exc

        if cache:
            with self._lock:
                self._cache[cache_key] = _CacheEntry(
                    expires_at=now + self._settings.provider_cache_seconds,
                    value=deepcopy(value),
                )
                self._cache.move_to_end(cache_key)
                while len(self._cache) > self._MAX_CACHE_ENTRIES:
                    self._cache.popitem(last=False)
        return value

    def autocomplete(
        self,
        input_text: str,
        *,
        location: Optional[str] = None,
        language: Optional[str] = None,
        types: Optional[str] = None,
        strictbounds: Optional[bool] = None,
    ) -> Optional[Any]:
        params = {"input": input_text}
        if location is not None:
            params["location"] = location
        if language is not None:
            params["language"] = language
        if types is not None:
            params["types"] = types
        if strictbounds is not None:
            params["strictbounds"] = strictbounds
        return self.request_json("GET", "/places/v1/autocomplete", params=params)

    def place_details(
        self, place_id: str, *, language: Optional[str] = None
    ) -> Optional[Any]:
        params = {"place_id": place_id}
        if language is not None:
            params["language"] = language
        return self.request_json("GET", "/places/v1/details", params=params)

    def reverse_geocode(
        self, latlng: str, *, language: Optional[str] = None
    ) -> Optional[Any]:
        params = {"latlng": latlng}
        if language is not None:
            params["language"] = language
        return self.request_json("GET", "/places/v1/reverse-geocode", params=params)

    def geocode(
        self, address: str, *, language: Optional[str] = None
    ) -> Optional[Any]:
        params = {"address": address}
        if language is not None:
            params["language"] = language
        return self.request_json("GET", "/places/v1/geocode", params=params)

    def directions(
        self,
        origin: str,
        destination: str,
        *,
        mode: str,
        overview: str = "full",
        steps: bool = False,
        language: Optional[str] = None,
    ) -> Optional[Any]:
        """Call the documented Ola Maps Directions POST endpoint."""
        params = {
            "origin": origin,
            "destination": destination,
            "mode": mode,
            "overview": overview,
            "steps": steps,
        }
        if language is not None:
            params["language"] = language
        return self.request_json("POST", "/routing/v1/directions", params=params)

    @staticmethod
    def _normalize_path(path: str) -> str:
        if not isinstance(path, str) or not path.startswith("/") or path.startswith("//"):
            raise ValueError("Ola Maps path must be a relative API path")
        return path

    @staticmethod
    def _cache_key(method: str, path: str, params: Any, json_body: Any) -> str:
        return repr((method, path, OlaMapsAdapter._redact_cache_value(params), json_body))

    @staticmethod
    def _redact_cache_value(value: Any) -> Any:
        if isinstance(value, Mapping):
            return {
                key: "[REDACTED]" if str(key).lower() in {"api_key", "authorization"}
                else OlaMapsAdapter._redact_cache_value(item)
                for key, item in value.items()
            }
        if isinstance(value, (list, tuple)):
            return tuple(OlaMapsAdapter._redact_cache_value(item) for item in value)
        return value

    def _take_rate_limit_slot(self, now: float) -> None:
        with self._lock:
            window_start = now - 60.0
            while self._request_times and self._request_times[0] <= window_start:
                self._request_times.popleft()
            if len(self._request_times) >= self._settings.provider_rate_limit_per_minute:
                raise OlaMapsRateLimitError("Ola Maps local rate limit reached")
            self._request_times.append(now)


ola_maps_adapter = OlaMapsAdapter()
