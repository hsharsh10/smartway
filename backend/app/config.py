"""Centralized, backend-only provider configuration.

Secrets are read from the process environment and are never included in
public settings responses or log messages.
"""

from dataclasses import dataclass
import os
from pathlib import Path


def _load_backend_env() -> None:
    """Load backend/.env without overriding deployment-provided variables."""
    env_path = Path(__file__).resolve().parents[1] / ".env"
    if not env_path.is_file():
        return

    try:
        lines = env_path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return

    for raw_line in lines:
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[7:].lstrip()
        name, separator, value = line.partition("=")
        name = name.strip()
        if not separator or not name or not name.replace("_", "").isalnum():
            continue
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in {"'", '"'}:
            value = value[1:-1]
        os.environ.setdefault(name, value)


_load_backend_env()


def _env_bool(name: str, default: bool = False) -> bool:
    value = os.getenv(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def _env_float(name: str, default: float) -> float:
    try:
        value = float(os.getenv(name, str(default)))
    except (TypeError, ValueError):
        return default
    return value if value > 0 else default


@dataclass(frozen=True)
class ProviderSettings:
    ola_maps_api_key: str = os.getenv("OLA_MAPS_API_KEY", "").strip()
    ola_maps_base_url: str = os.getenv("OLA_MAPS_BASE_URL", "https://api.olamaps.io").rstrip("/")
    ola_maps_enabled: bool = _env_bool("OLA_MAPS_ENABLED", True)
    dtc_api_key: str = os.getenv("DTC_API_KEY", "").strip()
    dtc_realtime_base_url: str = os.getenv(
        "DTC_REALTIME_BASE_URL",
        "https://otd.delhi.gov.in/api/realtime/VehiclePositions.pb",
    ).rstrip("/")
    dtc_realtime_enabled: bool = _env_bool("DTC_REALTIME_ENABLED", True)
    dmrc_gtfs_path: Path = Path(os.getenv("DMRC_GTFS_PATH", "backend/data/raw/dmrc"))
    dtc_gtfs_path: Path = Path(os.getenv("DTC_GTFS_PATH", "backend/data/raw/dtc"))
    provider_timeout_seconds: float = _env_float("PROVIDER_TIMEOUT_SECONDS", 4.0)
    provider_cache_seconds: float = _env_float("PROVIDER_CACHE_SECONDS", 30.0)
    provider_rate_limit_per_minute: float = _env_float("PROVIDER_RATE_LIMIT_PER_MINUTE", 60.0)
    osrm_base_url: str = os.getenv("OSRM_BASE_URL", "").rstrip("/")
    osrm_walking_capable: bool = _env_bool("SMARTWAY_OSRM_WALKING_CAPABLE", False)

    @property
    def has_ola_maps_credentials(self) -> bool:
        return bool(self.ola_maps_api_key)

    @property
    def has_dtc_credentials(self) -> bool:
        return bool(self.dtc_api_key)


settings = ProviderSettings()
