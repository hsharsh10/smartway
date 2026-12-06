import os
from sqlalchemy.orm import Session
from backend.app.db.database import engine, Base, SessionLocal
from backend.app.models.models import (
    TransitStation, BusStop, TransitFareRule,
    MobilityProvider, ProviderVehicleCategory, FareObservation, UserPreference
)
from backend.app.services.pricing_service import normalize_observation_timestamp
from backend.app.services.metro_route_catalog import get_seed_metro_stations
from backend.app.provenance import FareClassification, VerificationStatus
import random
from datetime import datetime, timedelta

# Complete Delhi NCR Metro Network dataset (matching official DMRC network map)
DELHI_METRO_STATIONS = get_seed_metro_stations()

DTC_BUS_STOPS = [
    {"stop_id": "DTC_001", "name": "Connaught Place / Shivaji Stadium Terminal", "lat": 28.6298, "lon": 77.2118, "routes": "505, 522, 604, 725, 894", "is_terminal": True},
    {"stop_id": "DTC_002", "name": "Kashmere Gate ISBT", "lat": 28.6678, "lon": 77.2281, "routes": "100, 108, 205, 214, 901", "is_terminal": True},
    {"stop_id": "DTC_003", "name": "Anand Vihar ISBT", "lat": 28.6475, "lon": 77.3159, "routes": "73, 85, 340, 543, 85A", "is_terminal": True},
    {"stop_id": "DTC_004", "name": "Sarai Kale Khan ISBT", "lat": 28.5889, "lon": 77.2558, "routes": "311, 413, 507, 543A, 724", "is_terminal": True},
    {"stop_id": "DTC_005", "name": "AIIMS / Safdarjung Hospital", "lat": 28.5685, "lon": 77.2081, "routes": "433, 502, 505, 548, 623", "is_terminal": False},
    {"stop_id": "DTC_006", "name": "Dhaula Kuan Intersection", "lat": 28.5915, "lon": 77.1614, "routes": "711, 724, 729, 794, 883", "is_terminal": False},
    {"stop_id": "DTC_007", "name": "Nehru Place Bus Terminal", "lat": 28.5492, "lon": 77.2525, "routes": "425, 429, 534, 540, 724", "is_terminal": True},
    {"stop_id": "DTC_008", "name": "Lajpat Nagar Central Market", "lat": 28.5706, "lon": 77.2375, "routes": "419, 423, 433, 543, 724", "is_terminal": False},
    {"stop_id": "DTC_009", "name": "Cyber Hub / Shankar Chowk Gurgaon", "lat": 28.4981, "lon": 77.0894, "routes": "DTC-NCR-111, Gurugram Metropolitan Bus", "is_terminal": False},
    {"stop_id": "DTC_010", "name": "Noida Sector 37 Bus Stand", "lat": 28.5645, "lon": 77.3346, "routes": "34, 347, 392, 492", "is_terminal": True},
    {"stop_id": "DTC_011", "name": "Azadpur Bus Terminal", "lat": 28.7073, "lon": 77.1770, "routes": "100, 114, 120, 247, 901", "is_terminal": True},
    {"stop_id": "DTC_012", "name": "Uttam Nagar Bus Terminal", "lat": 28.6219, "lon": 77.0588, "routes": "761, 817, 824, 838, 890", "is_terminal": True},
    {"stop_id": "DTC_013", "name": "Rohini Sector 1 / Avantika Terminal", "lat": 28.7125, "lon": 77.1065, "routes": "102, 141, 990, 990A, 971", "is_terminal": True},
    {"stop_id": "DTC_014", "name": "Mehrauli Bus Terminal", "lat": 28.5175, "lon": 77.1850, "routes": "502, 505, 516, 534, 715", "is_terminal": True},
]

DMRC_FARE_RULES = [
    # DMRC Official Fare Structure
    {"system": "DMRC", "min_km": 0.0, "max_km": 2.0, "std": 11.0, "card": 9.90, "offpeak": 8.90},
    {"system": "DMRC", "min_km": 2.0, "max_km": 5.0, "std": 21.0, "card": 18.90, "offpeak": 17.00},
    {"system": "DMRC", "min_km": 5.0, "max_km": 12.0, "std": 32.0, "card": 28.80, "offpeak": 25.90},
    {"system": "DMRC", "min_km": 12.0, "max_km": 21.0, "std": 43.0, "card": 38.70, "offpeak": 34.80},
    {"system": "DMRC", "min_km": 21.0, "max_km": 32.0, "std": 54.0, "card": 48.60, "offpeak": 43.70},
    {"system": "DMRC", "min_km": 32.0, "max_km": 150.0, "std": 64.0, "card": 57.60, "offpeak": 51.80},

    # DTC Bus Slabs
    {"system": "DTC_NON_AC", "min_km": 0.0, "max_km": 4.0, "std": 5.0, "card": 5.0, "offpeak": 5.0},
    {"system": "DTC_NON_AC", "min_km": 4.0, "max_km": 10.0, "std": 10.0, "card": 10.0, "offpeak": 10.0},
    {"system": "DTC_NON_AC", "min_km": 10.0, "max_km": 100.0, "std": 15.0, "card": 15.0, "offpeak": 15.0},

    {"system": "DTC_AC", "min_km": 0.0, "max_km": 4.0, "std": 10.0, "card": 10.0, "offpeak": 10.0},
    {"system": "DTC_AC", "min_km": 4.0, "max_km": 8.0, "std": 15.0, "card": 15.0, "offpeak": 15.0},
    {"system": "DTC_AC", "min_km": 8.0, "max_km": 12.0, "std": 20.0, "card": 20.0, "offpeak": 20.0},
    {"system": "DTC_AC", "min_km": 12.0, "max_km": 100.0, "std": 25.0, "card": 25.0, "offpeak": 25.0},

    # Rapid Metro Flat Slabs
    {"system": "RAPID_METRO", "min_km": 0.0, "max_km": 100.0, "std": 20.0, "card": 18.0, "offpeak": 18.0},
]

MOBILITY_PROVIDERS = [
    {"code": "uber", "display": "Uber India", "is_metered": False},
    {"code": "ola", "display": "Ola Cabs", "is_metered": False},
    {"code": "rapido", "display": "Rapido", "is_metered": False},
    {"code": "delhi_govt", "display": "Delhi Govt Metered Auto", "is_metered": True},
]

PROVIDER_CATEGORIES = [
    # Uber
    {"provider": "uber", "code": "uber_go", "name": "Uber Go", "type": "cab", "base": 48.0, "base_dist": 1.0, "per_km": 14.8, "per_min": 1.6, "night_pct": 0.0, "wait": 1.5, "min_fare": 75.0},
    {"provider": "uber", "code": "uber_auto", "name": "Uber Auto", "type": "auto", "base": 32.0, "base_dist": 1.5, "per_km": 11.5, "per_min": 1.0, "night_pct": 25.0, "wait": 0.75, "min_fare": 35.0},
    {"provider": "uber", "code": "uber_moto", "name": "Uber Moto", "type": "bike", "base": 22.0, "base_dist": 1.0, "per_km": 7.5, "per_min": 0.8, "night_pct": 0.0, "wait": 0.5, "min_fare": 25.0},

    # Ola
    {"provider": "ola", "code": "ola_mini", "name": "Ola Mini", "type": "cab", "base": 50.0, "base_dist": 1.0, "per_km": 15.0, "per_min": 1.7, "night_pct": 0.0, "wait": 1.5, "min_fare": 80.0},
    {"provider": "ola", "code": "ola_auto", "name": "Ola Auto", "type": "auto", "base": 33.0, "base_dist": 1.5, "per_km": 11.4, "per_min": 1.0, "night_pct": 25.0, "wait": 0.75, "min_fare": 35.0},

    # Rapido
    {"provider": "rapido", "code": "rapido_bike", "name": "Rapido Bike", "type": "bike", "base": 20.0, "base_dist": 1.0, "per_km": 7.0, "per_min": 0.75, "night_pct": 0.0, "wait": 0.5, "min_fare": 25.0},
    {"provider": "rapido", "code": "rapido_auto", "name": "Rapido Auto", "type": "auto", "base": 30.0, "base_dist": 1.5, "per_km": 11.2, "per_min": 0.9, "night_pct": 25.0, "wait": 0.75, "min_fare": 35.0},
    {"provider": "rapido", "code": "rapido_cab", "name": "Rapido Cab", "type": "cab", "base": 46.0, "base_dist": 1.0, "per_km": 14.2, "per_min": 1.4, "night_pct": 0.0, "wait": 1.2, "min_fare": 70.0},

    # Govt Metered Auto
    {"provider": "delhi_govt", "code": "govt_metered_auto", "name": "Delhi Metered Auto", "type": "auto", "base": 30.0, "base_dist": 1.5, "per_km": 11.0, "per_min": 0.0, "night_pct": 25.0, "wait": 0.75, "min_fare": 30.0},
]

def seed_database():
    Base.metadata.create_all(bind=engine)
    db = SessionLocal()

    try:
        # 1. Seed or upgrade Transit Stations to canonical DMRC catalog
        existing_station_count = db.query(TransitStation).count()
        if existing_station_count != len(DELHI_METRO_STATIONS):
            if existing_station_count > 0:
                db.query(TransitStation).delete()
            for s in DELHI_METRO_STATIONS:
                station = TransitStation(
                    name=s["name"],
                    line_name=s["line"],
                    line_color=s["color"],
                    latitude=s["lat"],
                    longitude=s["lon"],
                    sequence_order=s["order"],
                    is_interchange=s["interchange"],
                    interchange_lines=s["interchange_lines"]
                )
                db.add(station)
            print(f"Seeded {len(DELHI_METRO_STATIONS)} DMRC stations.")

        # 2. Seed Bus Stops
        for b in DTC_BUS_STOPS:
            existing = db.query(BusStop).filter(BusStop.stop_id == b["stop_id"]).first()
            if not existing:
                stop = BusStop(
                    stop_id=b["stop_id"],
                    name=b["name"],
                    latitude=b["lat"],
                    longitude=b["lon"],
                    routes_serviced=b["routes"],
                    is_terminal=b["is_terminal"]
                )
                db.add(stop)
        db.commit()

        # 3. Seed Fare Rules
        if db.query(TransitFareRule).count() == 0:
            for r in DMRC_FARE_RULES:
                rule = TransitFareRule(
                    system=r["system"],
                    min_distance_km=r["min_km"],
                    max_distance_km=r["max_km"],
                    standard_fare=r["std"],
                    smart_card_fare=r["card"],
                    off_peak_fare=r["offpeak"]
                )
                db.add(rule)
            print(f"Seeded {len(DMRC_FARE_RULES)} transit fare rules.")

        # 4. Seed Mobility Providers & Categories
        if db.query(MobilityProvider).count() == 0:
            for p in MOBILITY_PROVIDERS:
                prov = MobilityProvider(code=p["code"], display_name=p["display"], is_metered=p["is_metered"])
                db.add(prov)

        if db.query(ProviderVehicleCategory).count() == 0:
            for c in PROVIDER_CATEGORIES:
                cat = ProviderVehicleCategory(
                    provider_code=c["provider"],
                    category_code=c["code"],
                    display_name=c["name"],
                    vehicle_type=c["type"],
                    base_fare=c["base"],
                    base_distance_km=c["base_dist"],
                    per_km_rate=c["per_km"],
                    per_minute_rate=c["per_min"],
                    night_surcharge_pct=c["night_pct"],
                    waiting_charge_per_min=c["wait"],
                    minimum_fare=c["min_fare"]
                )
                db.add(cat)
            print(f"Seeded {len(PROVIDER_CATEGORIES)} provider vehicle categories.")

        # 5. Seed Initial Fare Observations for ML Calibration
        if db.query(FareObservation).count() == 0:
            observations = []
            now = datetime.utcnow()
            random.seed(42)

            for i in range(1200):
                # Sample random points around Delhi NCR
                pickup_lat = 28.50 + random.random() * 0.25
                pickup_lon = 77.10 + random.random() * 0.25
                dist_km = round(random.uniform(1.5, 38.0), 2)
                # Traffic speed between 15 km/h and 35 km/h
                speed = random.uniform(18.0, 32.0)
                dur_min = round((dist_km / speed) * 60.0, 1)

                cat = random.choice(PROVIDER_CATEGORIES)
                hour = random.randint(0, 23)
                day = random.randint(0, 6)
                is_peak = (8 <= hour <= 11) or (17 <= hour <= 21)
                is_weekend = day >= 5

                # Surge dynamics in Delhi
                surge = 1.0
                if is_peak:
                    surge = round(random.uniform(1.1, 1.45), 2)
                elif 0 <= hour <= 5 and cat["night_pct"] > 0:
                    surge = 1.25

                # Baseline computation
                base_dist = cat["base_dist"]
                chargeable_dist = max(0.0, dist_km - base_dist)
                calculated = cat["base"] + (chargeable_dist * cat["per_km"]) + (dur_min * cat["per_min"])
                quoted = round(max(cat["min_fare"], calculated * surge) + random.uniform(-6, 6), 1)

                obs = FareObservation(
                    provider_code=cat["provider"],
                    category_code=cat["code"],
                    pickup_lat=pickup_lat,
                    pickup_lon=pickup_lon,
                    drop_lat=pickup_lat + (dist_km * 0.007),
                    drop_lon=pickup_lon + (dist_km * 0.007),
                    distance_km=dist_km,
                    duration_min=dur_min,
                    quoted_fare=quoted,
                    surge_multiplier=surge,
                    hour_of_day=hour,
                    day_of_week=day,
                    is_weekend=is_weekend,
                    is_peak_hour=is_peak,
                    source="OBSERVED",
                    classification=FareClassification.SYNTHETIC_CALIBRATION.value,
                    verification_status=VerificationStatus.UNREVIEWED.value,
                    ingested_at=normalize_observation_timestamp(now),
                    recorded_at=normalize_observation_timestamp(
                        now - timedelta(hours=random.randint(1, 300))
                    ),
                )
                observations.append(obs)

            db.bulk_save_objects(observations)
            print(f"Seeded {len(observations)} historical fare observations for Delhi NCR ML calibration.")

        # 6. Default User Preference
        if db.query(UserPreference).count() == 0:
            db.add(UserPreference(
                user_id="default_user",
                max_walking_meters=1500,
                max_budget_inr=500.0,
                preferred_mode="all",
                has_dmrc_smart_card=True,
                qualifies_for_pink_pass=False,
                prioritize_accessibility=False,
                speed_vs_cost_priority="best_overall"
            ))

        db.commit()
        print("Database seed completed successfully.")
    except Exception as e:
        db.rollback()
        print(f"Error seeding database: {e}")
        raise e
    finally:
        db.close()

if __name__ == "__main__":
    seed_database()
