"""Shared Delhi-NCR temporal feature semantics.

Database timestamps remain naive UTC. Traffic features are interpreted in
Asia/Kolkata so capture, training, and prediction use the same local clock.
"""

from datetime import datetime, timedelta, timezone

try:
    from zoneinfo import ZoneInfo
    DELHI_TIMEZONE = ZoneInfo("Asia/Kolkata")
    TIMEZONE_SOURCE = "Asia/Kolkata"
except (ImportError, KeyError):  # pragma: no cover - Windows fallback only
    DELHI_TIMEZONE = timezone(timedelta(hours=5, minutes=30))
    TIMEZONE_SOURCE = "fixed IST UTC+05:30 fallback"


def as_utc_aware(value: datetime) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def delhi_temporal_features(value: datetime) -> dict[str, int]:
    """Return hour/day/weekend/peak features in Delhi local time."""
    local = as_utc_aware(value).astimezone(DELHI_TIMEZONE)
    return {
        "hour_of_day": local.hour,
        "day_of_week": local.weekday(),
        "is_weekend": int(local.weekday() >= 5),
        "is_peak_hour": int((8 <= local.hour <= 11) or (17 <= local.hour <= 21)),
    }
