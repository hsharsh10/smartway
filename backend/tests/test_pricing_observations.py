from datetime import datetime, timedelta, timezone
import math
import pytest
from types import SimpleNamespace
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from backend.app.db.database import Base
from backend.app.models.models import FareObservation
from backend.app.schemas.schemas import FareSource
from backend.app.services.pricing_service import PricingService, normalize_observation_timestamp

NOW = datetime(2026,1,1,12,tzinfo=timezone.utc)
P, D = (28.61,77.20), (28.62,77.21)

@pytest.fixture
def db():
    engine=create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    session=sessionmaker(bind=engine)()
    try: yield session
    finally: session.close(); engine.dispose()

def add(db, **kw):
    vals=dict(provider_code="rapido",category_code="rapido_bike",pickup_lat=P[0],pickup_lon=P[1],
        drop_lat=D[0],drop_lon=D[1],distance_km=5.,duration_min=20.,quoted_fare=100.,
        surge_multiplier=1.,hour_of_day=12,day_of_week=0,source="LIVE_QUOTE",
        recorded_at=NOW.replace(tzinfo=None), classification="VERIFIED_PROVIDER_QUOTE",
        verification_status="VERIFIED", quote_captured_at=NOW.replace(tzinfo=None),
        quote_expires_at=(NOW + timedelta(minutes=15)).replace(tzinfo=None))
    vals.update(kw)
    if "quote_captured_at" not in kw and "recorded_at" in kw:
        vals["quote_captured_at"] = vals["recorded_at"]
    o=FareObservation(**vals); db.add(o); db.commit(); return o

def est(db, now=NOW, **kw):
    args=dict(provider_code="rapido",category_code="rapido_bike",distance_km=5.,duration_min=20.,
        pickup_lat=P[0],pickup_lon=P[1],drop_lat=D[0],drop_lon=D[1],travel_dt=now)
    args.update(kw); return PricingService().get_ride_fare_estimate(db=db,**args)

def ml(monkeypatch):
    monkeypatch.setattr("backend.app.services.pricing_service.ml_service.predict_fare",
                        lambda **kw:(222.,200.,244.,"Low"))

def fail_ml(monkeypatch):
    def fail(**kw): raise RuntimeError("unavailable")
    monkeypatch.setattr("backend.app.services.pricing_service.ml_service.predict_fare",fail)

@pytest.mark.parametrize("provider,category",[("uber","rapido_bike"),("rapido","rapido_auto")])
def test_provider_and_category_exact(db,monkeypatch,provider,category):
    add(db,provider_code=provider,category_code=category); ml(monkeypatch)
    assert est(db).source==FareSource.ML_PREDICTED

def test_pickup_only_outside(db,monkeypatch):
    add(db,pickup_lat=28.615); ml(monkeypatch); assert est(db).source==FareSource.ML_PREDICTED

def test_drop_only_outside(db,monkeypatch):
    add(db,drop_lat=28.625); ml(monkeypatch); assert est(db).source==FareSource.ML_PREDICTED

def test_geo_exact_boundary_both_endpoints(db):
    svc=PricingService(); dx=math.degrees(svc.geo_tolerance_m/6371000)
    add(db,pickup_lat=0.,pickup_lon=dx,drop_lat=1.,drop_lon=1.+dx)
    assert svc._coordinates_within_meters(0,0,0,dx,svc.geo_tolerance_m)
    assert svc._coordinates_within_meters(1,1,1,1+dx,svc.geo_tolerance_m)
    result=svc.get_ride_fare_estimate(db,"rapido","rapido_bike",5,20,0,0,1,1,NOW)
    assert result.source==FareSource.OBSERVED

@pytest.mark.parametrize("lat,lon",[(None,77),(28,None),("x",77),(91,0),(-91,0),(0,181),(0,-181),
    (float("nan"),0),(0,float("inf"))])
def test_invalid_observation_coordinates_rejected(db,monkeypatch,lat,lon):
    # Malformed stored values are not inserted into SQLite: validate them using
    # a controlled observation object while exercising the public pricing method.
    stored_lat = lat if lat is not None else 0
    stored_lon = lon if lon is not None else 0
    if isinstance(stored_lat, str) or (isinstance(stored_lat, float) and not math.isfinite(stored_lat)) \
            or isinstance(stored_lon, float) and not math.isfinite(stored_lon):
        observation = SimpleNamespace(provider_code="rapido", category_code="rapido_bike",
            pickup_lat=stored_lat, pickup_lon=stored_lon, drop_lat=D[0], drop_lon=D[1],
            distance_km=5., duration_min=20., quoted_fare=100., surge_multiplier=1.,
            recorded_at=NOW.replace(tzinfo=None), id=1)
        real_query = db.query
        class ObservationQuery:
            def filter(self, *args, **kwargs): return self
            def all(self): return [observation]
        monkeypatch.setattr(db, "query", lambda model: ObservationQuery()
            if model is FareObservation else real_query(model))
    else:
        add(db, pickup_lat=stored_lat, pickup_lon=stored_lon)
    ml(monkeypatch)
    # Missing request or observation coordinates are safely rejected.
    req_lat,req_lon=(None,77) if lat is None else ((28,None) if lon is None else (P[0],P[1]))
    if isinstance(lat, str) or isinstance(lon, str) \
            or (isinstance(lat, float) and not math.isfinite(lat)) \
            or (isinstance(lon, float) and not math.isfinite(lon)):
        req_lat, req_lon = lat, lon
    result=est(db,pickup_lat=req_lat,pickup_lon=req_lon)
    assert result.source==FareSource.ML_PREDICTED

@pytest.mark.parametrize("distance",[4.49,5.51])
def test_distance_outside(db,monkeypatch,distance):
    add(db,distance_km=distance); ml(monkeypatch); assert est(db).source==FareSource.ML_PREDICTED

@pytest.mark.parametrize("duration",[15.99,24.01])
def test_duration_outside(db,monkeypatch,duration):
    add(db,duration_min=duration); ml(monkeypatch); assert est(db).source==FareSource.ML_PREDICTED

@pytest.mark.parametrize("distance,duration",[(4.5,16),(5.5,24)])
def test_distance_duration_boundaries(db,distance,duration):
    add(db,distance_km=distance,duration_min=duration)
    assert est(db).source==FareSource.OBSERVED

@pytest.mark.parametrize("source",["OBSERVED","SYNTHETIC_CALIBRATED"])
def test_non_live_sources_rejected(db,monkeypatch,source):
    add(db,source=source); ml(monkeypatch); assert est(db).source==FareSource.ML_PREDICTED

def test_live_quote_selected(db):
    add(db,quoted_fare=137)
    result=est(db)
    assert result.source==FareSource.OBSERVED and result.fare_inr==137 and result.confidence=="Medium"

@pytest.mark.parametrize("recorded",[
    NOW.replace(tzinfo=None), NOW.astimezone(timezone(timedelta(hours=5,minutes=30)))])
def test_naive_and_aware_recorded_timestamps(db,recorded):
    stored = normalize_observation_timestamp(recorded)
    add(db,recorded_at=stored)
    assert stored == NOW.replace(tzinfo=None)
    assert est(db).source==FareSource.OBSERVED

def test_mixed_timezone_timestamp(db):
    add(db,recorded_at=NOW.replace(tzinfo=None))
    assert est(db,travel_dt=NOW.astimezone(timezone(timedelta(hours=-7)))).source==FareSource.OBSERVED

def test_stale_and_future_rejected(db,monkeypatch):
    add(db,recorded_at=(NOW-timedelta(minutes=16)).replace(tzinfo=None))
    add(db,recorded_at=(NOW+timedelta(seconds=1)).replace(tzinfo=None))
    ml(monkeypatch); assert est(db).source==FareSource.ML_PREDICTED

@pytest.mark.parametrize("name,raw,expected",[
    ("FARE_OBSERVATION_GEO_TOLERANCE_M",None,250.),
    ("FARE_OBSERVATION_DISTANCE_TOLERANCE_RATIO",None,.10),
    ("FARE_OBSERVATION_DURATION_TOLERANCE_RATIO",None,.20),
    ("FARE_OBSERVATION_GEO_TOLERANCE_M","400",400.),
    ("FARE_OBSERVATION_DISTANCE_TOLERANCE_RATIO",".3",.3),
    ("FARE_OBSERVATION_DURATION_TOLERANCE_RATIO",".4",.4)])
def test_config_defaults_and_valid_overrides(monkeypatch,name,raw,expected):
    for n,_,_ in PricingService.LIMITS: monkeypatch.delenv(n,raising=False)
    if raw is not None: monkeypatch.setenv(name,raw)
    s=PricingService()
    attr={"FARE_OBSERVATION_GEO_TOLERANCE_M":"geo_tolerance_m",
          "FARE_OBSERVATION_DISTANCE_TOLERANCE_RATIO":"distance_tolerance_ratio",
          "FARE_OBSERVATION_DURATION_TOLERANCE_RATIO":"duration_tolerance_ratio"}[name]
    assert getattr(s,attr)==expected

@pytest.mark.parametrize("raw",["bad","-1","nan","inf","5001"])
def test_invalid_geo_config_warns(monkeypatch,caplog,raw):
    monkeypatch.setenv("FARE_OBSERVATION_GEO_TOLERANCE_M",raw)
    with caplog.at_level("WARNING"): s=PricingService()
    assert s.geo_tolerance_m==250 and "Invalid FARE_OBSERVATION_GEO_TOLERANCE_M" in caplog.text

def test_invalid_other_configs_warn(monkeypatch,caplog):
    monkeypatch.setenv("FARE_OBSERVATION_DISTANCE_TOLERANCE_RATIO","-1")
    monkeypatch.setenv("FARE_OBSERVATION_DURATION_TOLERANCE_RATIO","inf")
    with caplog.at_level("WARNING"): s=PricingService()
    assert s.distance_tolerance_ratio==.10 and s.duration_tolerance_ratio==.20

def test_no_observation_ml_succeeds(db,monkeypatch):
    ml(monkeypatch); result=est(db)
    assert result.source==FareSource.ML_PREDICTED and result.fare_inr==222

def test_ml_failure_tier_four(db,monkeypatch):
    fail_ml(monkeypatch); result=est(db)
    assert result.source==FareSource.ESTIMATED_FALLBACK and result.fare_inr==30+4*14+20*1.5

def test_official_government_tariff(db,monkeypatch):
    ml(monkeypatch)
    result=est(db,provider_code="delhi_govt",category_code="govt_metered_auto")
    assert result.source==FareSource.ESTIMATED_FALLBACK
    assert result.fare_inr==round(30+3.5*11+5*.75,1)
