from datetime import datetime, timezone
from enum import Enum
from typing import Optional


class FareClassification(str, Enum):
    VERIFIED_PROVIDER_QUOTE = "VERIFIED_PROVIDER_QUOTE"
    MANUAL_PROVIDER_QUOTE = "MANUAL_PROVIDER_QUOTE"
    USER_REPORTED_QUOTE = "USER_REPORTED_QUOTE"
    SYNTHETIC_CALIBRATION = "SYNTHETIC_CALIBRATION"
    OFFICIAL_TARIFF = "OFFICIAL_TARIFF"


class VerificationStatus(str, Enum):
    UNREVIEWED = "UNREVIEWED"
    VERIFIED = "VERIFIED"
    REJECTED = "REJECTED"


class FareType(str, Enum):
    EXACT = "EXACT"
    RANGE = "RANGE"


class MeasurementSource(str, Enum):
    PROVIDER = "PROVIDER"
    GATIMARG = "GATIMARG"
    UNKNOWN = "UNKNOWN"


class ObservationSource(str, Enum):
    MANUAL_COLLECTION = "MANUAL_COLLECTION"


def normalize_utc_naive(value: Optional[datetime]) -> Optional[datetime]:
    """Normalize an aware timestamp to the database's naive-UTC convention."""
    if value is None:
        return None
    if value.tzinfo is None or value.utcoffset() is None:
        return value
    return value.astimezone(timezone.utc).replace(tzinfo=None)
