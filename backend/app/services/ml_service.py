import glob
import hashlib
import json
import os
from datetime import datetime, timezone
from math import isfinite
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import joblib
import numpy as np
import pandas as pd
from sklearn.metrics import mean_absolute_error
from sklearn.model_selection import train_test_split
from xgboost import XGBRegressor

from backend.app.provenance import FareClassification, VerificationStatus
from backend.app.temporal import delhi_temporal_features

MODEL_DIR = os.path.join(os.path.dirname(__file__), "..", "ml", "model_registry")
ELIGIBILITY_POLICY_VERSION = "fare-ml-eligibility-v1"
TRUSTED_ARTIFACT_PREFIX = "eligible-v1-"
EXPECTED_FEATURE_COUNT = 9


def compute_congestion_ratio(distance_km: float, duration_min: float) -> float:
    """Compute traffic congestion ratio vs. a 36 km/h Delhi NCR free-flow benchmark."""
    try:
        dist = float(distance_km)
        dur = float(duration_min)
    except (TypeError, ValueError, OverflowError):
        return 1.0
    if not isfinite(dist) or not isfinite(dur) or dist <= 0 or dur <= 0:
        return 1.0
    free_flow_min = max(1.0, (dist / 36.0) * 60.0)
    return round(min(3.5, max(0.8, dur / free_flow_min)), 3)


class ModelUnavailableError(RuntimeError):
    """Raised when no provenance-validated production model is available."""


class MLFareService:
    def __init__(self):
        os.makedirs(MODEL_DIR, exist_ok=True)
        self.models: Dict[str, Any] = {}
        self.metrics: Dict[str, Dict[str, float]] = {}
        self.load_or_train_all_models()

    def _get_model_key(self, provider_code: str, category_code: str) -> str:
        return f"{provider_code}_{category_code}"

    @staticmethod
    def _valid_observation(o) -> bool:
        try:
            values = tuple(float(value) for value in (
                o.quoted_fare, o.distance_km, o.duration_min,
                o.pickup_lat, o.pickup_lon, o.drop_lat, o.drop_lon,
            ))
        except (TypeError, ValueError, OverflowError):
            return False
        fare, distance, duration, pickup_lat, pickup_lon, drop_lat, drop_lon = values
        return (
            all(isfinite(value) for value in values)
            and fare > 0 and distance > 0 and duration > 0
            and -90 <= pickup_lat <= 90 and -180 <= pickup_lon <= 180
            and -90 <= drop_lat <= 90 and -180 <= drop_lon <= 180
        )

    @staticmethod
    def _valid_fare_metadata(o) -> bool:
        currency = getattr(o, "currency", None)
        # Legacy rows without explicit currency are not trusted for production ML.
        if currency != "INR":
            return False
        fare_type = getattr(o, "fare_type", None)
        if fare_type is None:
            return True
        if fare_type not in ("EXACT", "RANGE"):
            return False
        try:
            minimum = float(o.fare_min)
            maximum = float(o.fare_max)
            quoted = float(o.quoted_fare)
        except (TypeError, ValueError, OverflowError):
            return False
        if not all(isfinite(value) and value > 0 for value in (minimum, maximum, quoted)):
            return False
        if minimum > maximum or not minimum <= quoted <= maximum:
            return False
        return fare_type != "EXACT" or minimum == quoted == maximum

    def _eligible_observations(self, db, cat, training_cutoff: Optional[datetime] = None) -> List[Any]:
        """Return only exact, trusted LIVE_QUOTE records.

        Missing currency is intentionally excluded. Historical quote expiry is
        not considered here because expiry governs live pricing, not training.
        """
        from backend.app.models.models import FareObservation

        cutoff = (training_cutoff or datetime.now(timezone.utc))
        if cutoff.tzinfo is None or cutoff.utcoffset() is None:
            cutoff = cutoff.replace(tzinfo=timezone.utc)
        else:
            cutoff = cutoff.astimezone(timezone.utc)
        candidates = db.query(FareObservation).filter(
            FareObservation.provider_code == cat.provider_code,
            FareObservation.category_code == cat.category_code,
            FareObservation.source == "LIVE_QUOTE",
            FareObservation.classification == FareClassification.VERIFIED_PROVIDER_QUOTE.value,
            FareObservation.verification_status == VerificationStatus.VERIFIED.value,
            FareObservation.quote_captured_at.isnot(None),
        ).all()
        eligible = []
        for o in candidates:
            if o.id is None or not isinstance(o.quote_captured_at, datetime):
                continue
            captured = o.quote_captured_at
            if captured.tzinfo is None or captured.utcoffset() is None:
                captured = captured.replace(tzinfo=timezone.utc)
            else:
                captured = captured.astimezone(timezone.utc)
            if captured > cutoff:
                continue
            if self._valid_observation(o) and self._valid_fare_metadata(o):
                eligible.append(o)
        return eligible

    @staticmethod
    def _dataset_fingerprint(observations: List[Any]) -> str:
        row_ids = ":".join(str(o.id) for o in sorted(observations, key=lambda item: item.id))
        return hashlib.sha256(row_ids.encode("utf-8")).hexdigest()

    @staticmethod
    def _artifact_sha256(path: Path) -> str:
        digest = hashlib.sha256()
        with path.open("rb") as artifact:
            for block in iter(lambda: artifact.read(1024 * 1024), b""):
                digest.update(block)
        return digest.hexdigest()

    @staticmethod
    def _metadata_is_valid(metadata: dict, metadata_path: Path, model_path: Path,
                           provider_code: str, category_code: str,
                           observations: List[Any]) -> bool:
        required = {
            "provider_code", "category_code", "model_version", "training_timestamp",
            "training_record_count", "dataset_fingerprint", "eligibility_policy_version",
            "validation_metrics", "artifact_path", "artifact_sha256", "provenance",
        }
        if not required.issubset(metadata):
            return False
        if metadata["provider_code"] != provider_code or metadata["category_code"] != category_code:
            return False
        if not str(metadata["model_version"]).startswith(TRUSTED_ARTIFACT_PREFIX):
            return False
        if metadata["eligibility_policy_version"] != ELIGIBILITY_POLICY_VERSION:
            return False
        if metadata["training_record_count"] != len(observations):
            return False
        if metadata["dataset_fingerprint"] != MLFareService._dataset_fingerprint(observations):
            return False
        if metadata["artifact_path"] != model_path.name:
            return False
        if metadata["artifact_sha256"] != MLFareService._artifact_sha256(model_path):
            return False
        if metadata["provenance"] != {
            "classification": FareClassification.VERIFIED_PROVIDER_QUOTE.value,
            "verification_status": VerificationStatus.VERIFIED.value,
        }:
            return False
        metrics = metadata["validation_metrics"]
        if not isinstance(metrics, dict) or not {"mae", "mdae", "e90", "samples"}.issubset(metrics):
            return False
        return metadata_path.parent.resolve() == model_path.parent.resolve()

    def _trusted_model(self, key: str, provider_code: str, category_code: str,
                       observations: List[Any]) -> Optional[Tuple[Any, Dict[str, float]]]:
        registry = Path(MODEL_DIR).resolve()
        pattern = str(registry / f"{key}.{TRUSTED_ARTIFACT_PREFIX}*.metadata.json")
        for metadata_name in sorted(glob.glob(pattern), reverse=True):
            metadata_path = Path(metadata_name).resolve()
            try:
                metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
                artifact_path = (registry / metadata["artifact_path"]).resolve()
                if artifact_path.parent != registry or not artifact_path.is_file():
                    continue
                if not self._metadata_is_valid(metadata, metadata_path, artifact_path,
                                               provider_code, category_code, observations):
                    continue
                loaded_model = joblib.load(artifact_path)
                if getattr(loaded_model, "n_features_in_", EXPECTED_FEATURE_COUNT) != EXPECTED_FEATURE_COUNT:
                    continue
                return loaded_model, metadata["validation_metrics"]
            except Exception:
                continue
        return None

    def load_or_train_all_models(self):
        """Load only metadata-validated models or train from eligible records."""
        from backend.app.db.database import SessionLocal
        from backend.app.models.models import ProviderVehicleCategory

        db = SessionLocal()
        try:
            for cat in db.query(ProviderVehicleCategory).all():
                key = self._get_model_key(cat.provider_code, cat.category_code)
                eligible = self._eligible_observations(db, cat)
                trusted = self._trusted_model(key, cat.provider_code, cat.category_code, eligible)
                if trusted is not None:
                    self.models[key], self.metrics[key] = trusted
                elif len(eligible) >= 30:
                    self._train_category_model(db, cat, eligible)
        finally:
            db.close()

    def _new_artifact_paths(self, key: str) -> Tuple[Path, Path, str]:
        version = datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S%f")
        model_version = f"{TRUSTED_ARTIFACT_PREFIX}{version}"
        registry = Path(MODEL_DIR)
        return (
            registry / f"{key}.{model_version}.joblib",
            registry / f"{key}.{model_version}.metadata.json",
            model_version,
        )

    def _train_category_model(self, db, cat, observations: Optional[List[Any]] = None):
        key = self._get_model_key(cat.provider_code, cat.category_code)
        observations = observations if observations is not None else self._eligible_observations(db, cat)
        if len(observations) < 30:
            return

        records = [{
            "distance_km": o.distance_km,
            "duration_min": o.duration_min,
            "congestion_ratio": compute_congestion_ratio(o.distance_km, o.duration_min),
            "hour_of_day": o.hour_of_day,
            "day_of_week": o.day_of_week,
            "is_weekend": 1 if o.is_weekend else 0,
            "is_peak_hour": 1 if o.is_peak_hour else 0,
            "pickup_lat": o.pickup_lat,
            "pickup_lon": o.pickup_lon,
            "quoted_fare": o.quoted_fare,
        } for o in observations]
        df = pd.DataFrame(records)
        X = df.drop(columns=["quoted_fare"])
        y = df["quoted_fare"]
        X_train, X_test, y_train, y_test = train_test_split(
            X, y, test_size=0.2, random_state=42
        )
        model = XGBRegressor(
            n_estimators=60, max_depth=4, learning_rate=0.08,
            subsample=0.85, random_state=42
        )
        model.fit(X_train, y_train)
        preds = model.predict(X_test)
        abs_errors = np.abs(preds - y_test)
        metrics = {
            "mae": float(mean_absolute_error(y_test, preds)),
            "mdae": float(np.median(abs_errors)),
            "e90": float(np.percentile(abs_errors, 90)),
            "samples": len(df),
        }

        model_path, metadata_path, model_version = self._new_artifact_paths(key)
        # Versioned names ensure legacy artifacts are never overwritten.
        joblib.dump(model, model_path)
        metadata = {
            "provider_code": cat.provider_code,
            "category_code": cat.category_code,
            "model_version": model_version,
            "training_timestamp": datetime.now(timezone.utc).replace(tzinfo=None).isoformat(),
            "training_record_count": len(observations),
            "dataset_fingerprint": self._dataset_fingerprint(observations),
            "eligibility_policy_version": ELIGIBILITY_POLICY_VERSION,
            "feature_count": EXPECTED_FEATURE_COUNT,
            "validation_metrics": metrics,
            "artifact_path": model_path.name,
            "artifact_sha256": self._artifact_sha256(model_path),
            "provenance": {
                "classification": FareClassification.VERIFIED_PROVIDER_QUOTE.value,
                "verification_status": VerificationStatus.VERIFIED.value,
            },
        }
        metadata_path.write_text(json.dumps(metadata, sort_keys=True, indent=2), encoding="utf-8")
        self.models[key] = model
        self.metrics[key] = metrics

    def predict_fare(
        self,
        provider_code: str,
        category_code: str,
        distance_km: float,
        duration_min: float,
        pickup_lat: float,
        pickup_lon: float,
        travel_dt: Optional[datetime] = None,
        base_fare: float = 30.0,
        min_fare: float = 30.0,
    ) -> Tuple[float, float, float, str]:
        """Predict using a metadata-validated traffic-aware model, or signal safe fallback."""
        key = self._get_model_key(provider_code, category_code)
        model = self.models.get(key)
        metrics = self.metrics.get(key)
        if model is None or not isinstance(metrics, dict):
            raise ModelUnavailableError(f"No trusted production model for {key}")

        now = travel_dt or datetime.now(timezone.utc)
        temporal = delhi_temporal_features(now)
        congestion_ratio = compute_congestion_ratio(distance_km, duration_min)
        feature_data = pd.DataFrame([{
            "distance_km": distance_km,
            "duration_min": duration_min,
            "congestion_ratio": congestion_ratio,
            "hour_of_day": temporal["hour_of_day"],
            "day_of_week": temporal["day_of_week"],
            "is_weekend": temporal["is_weekend"],
            "is_peak_hour": temporal["is_peak_hour"],
            "pickup_lat": pickup_lat,
            "pickup_lon": pickup_lon,
        }])
        pred_val = max(min_fare, round(float(model.predict(feature_data)[0]), 1))
        mdae = float(metrics["mdae"])
        e90 = float(metrics["e90"])
        range_min = max(min_fare, round(pred_val - (1.25 * mdae), 1))
        range_max = round(pred_val + (1.25 * e90), 1)
        mae = float(metrics["mae"])
        confidence = "High" if mae <= 7.0 else "Medium" if mae <= 15.0 else "Low"
        return pred_val, range_min, range_max, confidence


class _LazyMLFareService:
    """Avoid database queries/model loading merely by importing this module."""

    def __init__(self):
        self._service: Optional[MLFareService] = None

    def _get(self) -> MLFareService:
        if self._service is None:
            self._service = MLFareService()
        return self._service

    def __getattr__(self, name):
        return getattr(self._get(), name)


ml_service = _LazyMLFareService()
