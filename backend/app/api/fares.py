from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, FiniteFloat
from sqlalchemy.orm import Session
from datetime import datetime
from backend.app.db.database import get_db
from backend.app.models.models import FareObservation, ProviderVehicleCategory
from backend.app.provenance import FareClassification, VerificationStatus
from backend.app.schemas.schemas import FareEstimate
from backend.app.services.pricing_service import pricing_service, normalize_observation_timestamp
from backend.app.services.ml_service import ml_service
from backend.app.temporal import delhi_temporal_features

router = APIRouter(prefix="/fares", tags=["Fares"])

class FareEstimateRequest(BaseModel):
    provider_code: str
    category_code: str
    distance_km: float
    duration_min: float
    pickup_lat: float
    pickup_lon: float
    drop_lat: float
    drop_lon: float

class FareObservationSubmit(BaseModel):
    provider_code: str
    category_code: str
    pickup_lat: FiniteFloat = Field(..., ge=-90.0, le=90.0)
    pickup_lon: FiniteFloat = Field(..., ge=-180.0, le=180.0)
    drop_lat: FiniteFloat = Field(..., ge=-90.0, le=90.0)
    drop_lon: FiniteFloat = Field(..., ge=-180.0, le=180.0)
    distance_km: FiniteFloat = Field(..., ge=0.0)
    duration_min: FiniteFloat = Field(..., ge=0.0)
    quoted_fare: FiniteFloat = Field(..., gt=0.0)
    surge_multiplier: FiniteFloat = Field(1.0, gt=0.0)
    quote_captured_at: datetime | None = None

@router.post("/estimate", response_model=FareEstimate)
def estimate_fare(req: FareEstimateRequest, db: Session = Depends(get_db)):
    """Computes fare using 4-tier pricing hierarchy with calibrated confidence intervals."""
    return pricing_service.get_ride_fare_estimate(
        db=db,
        provider_code=req.provider_code,
        category_code=req.category_code,
        distance_km=req.distance_km,
        duration_min=req.duration_min,
        pickup_lat=req.pickup_lat,
        pickup_lon=req.pickup_lon,
        drop_lat=req.drop_lat,
        drop_lon=req.drop_lon
    )

@router.post("/observe")
def record_fare_observation(obs: FareObservationSubmit, db: Session = Depends(get_db)):
    """Saves an unreviewed user-reported fare observation."""
    category = db.query(ProviderVehicleCategory).filter(
        ProviderVehicleCategory.provider_code == obs.provider_code,
        ProviderVehicleCategory.category_code == obs.category_code,
    ).first()
    if category is None:
        raise HTTPException(status_code=400, detail="Unknown provider/category combination")

    now = datetime.utcnow()
    capture_time = normalize_observation_timestamp(obs.quote_captured_at) or now
    temporal = delhi_temporal_features(capture_time)
    record = FareObservation(
        provider_code=obs.provider_code,
        category_code=obs.category_code,
        pickup_lat=obs.pickup_lat,
        pickup_lon=obs.pickup_lon,
        drop_lat=obs.drop_lat,
        drop_lon=obs.drop_lon,
        distance_km=obs.distance_km,
        duration_min=obs.duration_min,
        quoted_fare=obs.quoted_fare,
        surge_multiplier=obs.surge_multiplier,
        hour_of_day=temporal["hour_of_day"],
        day_of_week=temporal["day_of_week"],
        is_weekend=bool(temporal["is_weekend"]),
        is_peak_hour=bool(temporal["is_peak_hour"]),
        source="OBSERVED",
        recorded_at=normalize_observation_timestamp(now)
        ,classification=FareClassification.USER_REPORTED_QUOTE.value
        ,verification_status=VerificationStatus.UNREVIEWED.value
        ,quote_captured_at=capture_time
        ,ingested_at=normalize_observation_timestamp(now)
    )
    db.add(record)
    db.commit()
    return {"status": "success", "message": "Fare observation recorded for model calibration"}

@router.get("/models/metrics")
def get_ml_metrics():
    """Returns accuracy metrics (MAE, MdAE, E90) for all trained provider-vehicle models."""
    return ml_service.metrics
