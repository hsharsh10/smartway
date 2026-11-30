from datetime import datetime, timedelta, timezone
from math import asin, cos, isfinite, radians, sin, sqrt
import logging
import os
from typing import Dict, Any, Optional
from sqlalchemy.orm import Session

from backend.app.models.models import FareObservation, ProviderVehicleCategory
from backend.app.schemas.schemas import FareEstimate, FareSource
from backend.app.services.ml_service import compute_congestion_ratio, ml_service
from backend.app.temporal import DELHI_TIMEZONE, as_utc_aware

logger = logging.getLogger(__name__)


def normalize_observation_timestamp(value: Optional[datetime]) -> Optional[datetime]:
    """Return an observation timestamp in the database's naive-UTC convention."""
    if value is None:
        return None
    if value.tzinfo is None or value.utcoffset() is None:
        return value
    return value.astimezone(timezone.utc).replace(tzinfo=None)


def _describe_traffic(congestion_ratio: float) -> str:
    if congestion_ratio >= 1.4:
        return "Heavy Congestion / Surge Active"
    if congestion_ratio >= 1.15:
        return "Moderate Traffic"
    return "Free Flow / Normal Traffic"


class PricingService:
    # Explicit bounds: 5 km endpoint radius; at most 100% distance/duration variance.
    LIMITS = (
        ("FARE_OBSERVATION_GEO_TOLERANCE_M", 250.0, 5000.0),
        ("FARE_OBSERVATION_DISTANCE_TOLERANCE_RATIO", 0.10, 1.0),
        ("FARE_OBSERVATION_DURATION_TOLERANCE_RATIO", 0.20, 1.0),
    )

    def __init__(self):
        self.recent_cache: Dict[str, Dict[str, Any]] = {}
        vals = [self._setting(*x) for x in self.LIMITS]
        self.geo_tolerance_m, self.distance_tolerance_ratio, self.duration_tolerance_ratio = vals

    @staticmethod
    def _setting(name, default, maximum):
        raw = os.getenv(name)
        if raw is None:
            return default
        try:
            value = float(raw)
            if not isfinite(value) or value < 0 or value > maximum:
                raise ValueError()
            return value
        except (ValueError, TypeError):
            logger.warning("Invalid %s=%r; using default %s (allowed 0..%s)", name, raw, default, maximum)
            return default

    @staticmethod
    def _utc(value: Optional[datetime]) -> Optional[datetime]:
        if value is None:
            return None
        if value.tzinfo is None or value.utcoffset() is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)

    @staticmethod
    def _valid_pair(lat, lon):
        try:
            lat, lon = float(lat), float(lon)
        except (TypeError, ValueError, OverflowError):
            return False
        return isfinite(lat) and isfinite(lon) and -90 <= lat <= 90 and -180 <= lon <= 180

    @staticmethod
    def _coordinates_within_meters(lat1, lon1, lat2, lon2, tolerance_m):
        if not PricingService._valid_pair(lat1, lon1) or not PricingService._valid_pair(lat2, lon2):
            return False
        try:
            lat1, lon1, lat2, lon2 = map(float, (lat1, lon1, lat2, lon2))
            dlat, dlon = radians(lat2 - lat1), radians(lon2 - lon1)
            a = sin(dlat / 2) ** 2 + cos(radians(lat1)) * cos(radians(lat2)) * sin(dlon / 2) ** 2
            meters = 2 * 6371000 * asin(sqrt(min(1.0, max(0.0, a))))
            return isfinite(meters) and meters <= tolerance_m
        except (TypeError, ValueError, OverflowError):
            return False

    def _matches(self, o, now, distance_km, duration_min, pickup_lat, pickup_lon, drop_lat, drop_lon):
        captured = self._utc(getattr(o, "quote_captured_at", None))
        if captured is None or captured < now - timedelta(minutes=15) or captured > now:
            return False
        expires = self._utc(getattr(o, "quote_expires_at", None))
        if expires is not None and expires < now:
            return False
        try:
            od, ot, rd, rt = map(float, (o.distance_km, o.duration_min, distance_km, duration_min))
            if not all(map(isfinite, (od, ot, rd, rt))) or rd < 0 or rt < 0:
                return False
        except (TypeError, ValueError, OverflowError):
            return False
        if not rd * (1 - self.distance_tolerance_ratio) <= od <= rd * (1 + self.distance_tolerance_ratio):
            return False
        if not rt * (1 - self.duration_tolerance_ratio) <= ot <= rt * (1 + self.duration_tolerance_ratio):
            return False
        return (
            self._coordinates_within_meters(pickup_lat, pickup_lon, o.pickup_lat, o.pickup_lon, self.geo_tolerance_m)
            and self._coordinates_within_meters(drop_lat, drop_lon, o.drop_lat, o.drop_lon, self.geo_tolerance_m)
        )

    def get_ride_fare_estimate(
        self,
        db: Session,
        provider_code: str,
        category_code: str,
        distance_km: float,
        duration_min: float,
        pickup_lat: float,
        pickup_lon: float,
        drop_lat: float,
        drop_lon: float,
        travel_dt: Optional[datetime] = None,
    ) -> FareEstimate:
        now = self._utc(travel_dt) if travel_dt is not None else datetime.now(timezone.utc)
        cat = db.query(ProviderVehicleCategory).filter(
            ProviderVehicleCategory.category_code == category_code
        ).first()
        base_fare, min_fare = (cat.base_fare, cat.minimum_fare) if cat else (30.0, 30.0)

        congestion_ratio = compute_congestion_ratio(distance_km, duration_min)
        traffic_condition = _describe_traffic(congestion_ratio)

        # Special official tariff tier (checked in Delhi local clock).
        if provider_code == "delhi_govt" or category_code == "govt_metered_auto":
            local_now = as_utc_aware(now).astimezone(DELHI_TIMEZONE)
            night = local_now.hour >= 23 or local_now.hour < 5
            subtotal = 30.0 + max(0.0, distance_km - 1.5) * 11.0 + 5.0 * 0.75
            surcharge = subtotal * 0.25 if night else 0.0
            total = round(subtotal + surcharge, 1)
            return FareEstimate(
                fare_inr=total,
                range_min=round(total * 0.95, 1),
                range_max=round(total * 1.05, 1),
                confidence="High",
                source=FareSource.ESTIMATED_FALLBACK,
                data_freshness_desc="Official Delhi Transport Dept Metered Gazette",
                details={
                    "base_fare": 30.0,
                    "per_km_rate": 11.0,
                    "night_surcharge_inr": surcharge,
                    "meter_type": "GNCTD Approved Electronic Meter",
                    "congestion_ratio": congestion_ratio,
                    "traffic_condition": traffic_condition,
                },
                is_official_tariff=True,
            )

        # TIER 1: authorized live provider quote integration when configured.
        # TIER 2: only fresh, verified LIVE_QUOTE observations.
        candidates = db.query(FareObservation).filter(
            FareObservation.provider_code == provider_code,
            FareObservation.category_code == category_code,
            FareObservation.source == "LIVE_QUOTE",
            FareObservation.classification == "VERIFIED_PROVIDER_QUOTE",
            FareObservation.verification_status == "VERIFIED",
            FareObservation.quote_captured_at.isnot(None),
        ).all()
        recent = next(
            (
                o for o in candidates
                if self._matches(o, now, distance_km, duration_min, pickup_lat, pickup_lon, drop_lat, drop_lon)
            ),
            None,
        )
        if recent:
            return FareEstimate(
                fare_inr=round(recent.quoted_fare, 1),
                range_min=round(recent.quoted_fare * 0.95, 1),
                range_max=round(recent.quoted_fare * 1.05, 1),
                confidence="Medium",
                source=FareSource.OBSERVED,
                data_freshness_desc=f"Verified provider quote captured at {self._utc(recent.quote_captured_at).strftime('%H:%M')}",
                details={
                    "observed_surge": recent.surge_multiplier,
                    "source_id": recent.id,
                    "congestion_ratio": congestion_ratio,
                    "traffic_condition": traffic_condition,
                },
                classification=recent.classification,
                verification_status=recent.verification_status,
                verification_method=recent.verification_method,
                quote_captured_at=normalize_observation_timestamp(recent.quote_captured_at),
                quote_expires_at=normalize_observation_timestamp(recent.quote_expires_at),
            )

        # TIER 3: Calibrated ML fare prediction (provenance-gated + traffic-aware).
        try:
            pred, low, high, confidence = ml_service.predict_fare(
                provider_code=provider_code,
                category_code=category_code,
                distance_km=distance_km,
                duration_min=duration_min,
                pickup_lat=pickup_lat,
                pickup_lon=pickup_lon,
                travel_dt=now,
                base_fare=base_fare,
                min_fare=min_fare,
            )
            return FareEstimate(
                fare_inr=pred,
                range_min=low,
                range_max=high,
                confidence=confidence,
                source=FareSource.ML_PREDICTED,
                data_freshness_desc=f"Calibrated XGBoost Ensemble (CR: {congestion_ratio:.2f}x · {traffic_condition})",
                details={
                    "model": "XGBoost Regressor (Traffic & Provenance Aware)",
                    "congestion_ratio": congestion_ratio,
                    "traffic_condition": traffic_condition,
                    "calibrated_spread": round(high - low, 1),
                },
            )
        except Exception:
            pass

        # TIER 4: regulatory baseline formula fallback with traffic telemetry.
        chargeable = max(0.0, distance_km - (cat.base_distance_km if cat else 1.0))
        raw = base_fare + chargeable * (cat.per_km_rate if cat else 14.0) + duration_min * (cat.per_minute_rate if cat else 1.5)
        fare = max(min_fare, round(raw, 1))
        return FareEstimate(
            fare_inr=fare,
            range_min=round(fare * 0.88, 1),
            range_max=round(fare * 1.15, 1),
            confidence="Medium",
            source=FareSource.ESTIMATED_FALLBACK,
            data_freshness_desc=f"Provider tariff estimate (CR: {congestion_ratio:.2f}x · {traffic_condition})",
            details={
                "fallback": "Base + PerKm + PerMin",
                "congestion_ratio": congestion_ratio,
                "traffic_condition": traffic_condition,
            },
        )


pricing_service = PricingService()
