from datetime import datetime
from sqlalchemy import (
    Column, Integer, String, Float, Boolean, DateTime, Text, Enum, ForeignKey, Index
)
from sqlalchemy.orm import relationship
from backend.app.db.database import Base

class TransitStation(Base):
    __tablename__ = "transit_stations"
    __table_args__ = (
        Index("ix_transit_stations_line_sequence", "line_name", "sequence_order"),
        Index("ix_transit_stations_coordinates", "latitude", "longitude"),
    )

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(100), nullable=False, index=True)
    line_name = Column(String(50), nullable=False, index=True)  # Yellow, Blue, Red, Pink, Magenta, Violet, Airport Express, Rapid Metro, Aqua
    line_color = Column(String(20), nullable=False)            # Hex code e.g. #FFD700
    latitude = Column(Float, nullable=False, index=True)
    longitude = Column(Float, nullable=False, index=True)
    sequence_order = Column(Integer, nullable=False)
    is_interchange = Column(Boolean, default=False)
    interchange_lines = Column(String(200), default="")        # Comma-separated lines
    has_elevator = Column(Boolean, default=True)
    has_parking = Column(Boolean, default=True)
    zone_name = Column(String(50), default="Delhi NCR")


class DmrcDatasetImport(Base):
    __tablename__ = "dmrc_dataset_imports"

    id = Column(Integer, primary_key=True)
    dataset_key = Column(String(120), nullable=False, index=True)
    version = Column(String(64), nullable=False)
    source_path = Column(String(500), nullable=False)
    checksum_sha256 = Column(String(64), nullable=False, unique=True, index=True)
    imported_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    status = Column(String(20), nullable=False, default="DRY_RUN")
    calendar_status = Column(String(30), nullable=False)
    record_counts = Column(Text, nullable=False, default="{}")


class DmrcStop(Base):
    __tablename__ = "dmrc_gtfs_stops"

    id = Column(Integer, primary_key=True)
    dataset_id = Column(Integer, ForeignKey("dmrc_dataset_imports.id"), nullable=False, index=True)
    stop_id = Column(String(100), nullable=False, index=True)
    stop_code = Column(String(100), nullable=True)
    name = Column(String(200), nullable=False)
    latitude = Column(Float, nullable=False)
    longitude = Column(Float, nullable=False)
    parent_station = Column(String(100), nullable=True, index=True)
    location_type = Column(Integer, nullable=True)


class DmrcRoute(Base):
    __tablename__ = "dmrc_gtfs_routes"

    id = Column(Integer, primary_key=True)
    dataset_id = Column(Integer, ForeignKey("dmrc_dataset_imports.id"), nullable=False, index=True)
    route_id = Column(String(100), nullable=False, index=True)
    agency_id = Column(String(100), nullable=True)
    short_name = Column(String(200), nullable=True)
    long_name = Column(String(300), nullable=True)
    route_type = Column(Integer, nullable=True)


class DmrcServiceCalendar(Base):
    __tablename__ = "dmrc_gtfs_calendars"

    id = Column(Integer, primary_key=True)
    dataset_id = Column(Integer, ForeignKey("dmrc_dataset_imports.id"), nullable=False, index=True)
    service_id = Column(String(100), nullable=False, index=True)
    monday = Column(Boolean, nullable=False)
    tuesday = Column(Boolean, nullable=False)
    wednesday = Column(Boolean, nullable=False)
    thursday = Column(Boolean, nullable=False)
    friday = Column(Boolean, nullable=False)
    saturday = Column(Boolean, nullable=False)
    sunday = Column(Boolean, nullable=False)
    start_date = Column(String(8), nullable=False)
    end_date = Column(String(8), nullable=False)


class DmrcTrip(Base):
    __tablename__ = "dmrc_gtfs_trips"

    id = Column(Integer, primary_key=True)
    dataset_id = Column(Integer, ForeignKey("dmrc_dataset_imports.id"), nullable=False, index=True)
    trip_id = Column(String(100), nullable=False, index=True)
    route_id = Column(String(100), nullable=False, index=True)
    service_id = Column(String(100), nullable=False, index=True)
    shape_id = Column(String(100), nullable=True, index=True)
    direction_id = Column(Integer, nullable=True)
    headsign = Column(String(300), nullable=True)


class DmrcStopTime(Base):
    __tablename__ = "dmrc_gtfs_stop_times"

    id = Column(Integer, primary_key=True)
    dataset_id = Column(Integer, ForeignKey("dmrc_dataset_imports.id"), nullable=False, index=True)
    trip_id = Column(String(100), nullable=False, index=True)
    stop_id = Column(String(100), nullable=False, index=True)
    stop_sequence = Column(Integer, nullable=False)
    arrival_time = Column(String(20), nullable=True)
    departure_time = Column(String(20), nullable=True)
    shape_dist_traveled = Column(Float, nullable=True)


class DmrcShapePoint(Base):
    __tablename__ = "dmrc_gtfs_shape_points"

    id = Column(Integer, primary_key=True)
    dataset_id = Column(Integer, ForeignKey("dmrc_dataset_imports.id"), nullable=False, index=True)
    shape_id = Column(String(100), nullable=False, index=True)
    latitude = Column(Float, nullable=False)
    longitude = Column(Float, nullable=False)
    shape_sequence = Column(Integer, nullable=False)
    shape_dist_traveled = Column(Float, nullable=True)

class BusStop(Base):
    __tablename__ = "bus_stops"
    __table_args__ = (
        Index("ix_bus_stops_coordinates", "latitude", "longitude"),
    )

    id = Column(Integer, primary_key=True, index=True)
    stop_id = Column(String(50), unique=True, index=True)
    name = Column(String(100), nullable=False, index=True)
    latitude = Column(Float, nullable=False)
    longitude = Column(Float, nullable=False)
    routes_serviced = Column(Text, default="")                 # Comma-separated route numbers
    is_terminal = Column(Boolean, default=False)
    has_shelter = Column(Boolean, default=True)

class TransitFareRule(Base):
    __tablename__ = "transit_fare_rules"

    id = Column(Integer, primary_key=True, index=True)
    system = Column(String(50), nullable=False)                # DMRC, DTC_NON_AC, DTC_AC, RAPID_METRO, AQUA_LINE
    min_distance_km = Column(Float, nullable=False)
    max_distance_km = Column(Float, nullable=False)
    standard_fare = Column(Float, nullable=False)
    smart_card_fare = Column(Float, nullable=False)            # 10% discount on DMRC
    off_peak_fare = Column(Float, nullable=False)              # Additional 10% discount on DMRC off-peak
    currency = Column(String(10), default="INR")

class MobilityProvider(Base):
    __tablename__ = "mobility_providers"

    id = Column(Integer, primary_key=True, index=True)
    code = Column(String(50), unique=True, nullable=False)     # uber, ola, rapido, delhi_metered_auto
    display_name = Column(String(100), nullable=False)
    is_metered = Column(Boolean, default=False)
    is_active = Column(Boolean, default=True)

class ProviderVehicleCategory(Base):
    __tablename__ = "provider_vehicle_categories"

    id = Column(Integer, primary_key=True, index=True)
    provider_code = Column(String(50), nullable=False, index=True)
    category_code = Column(String(50), nullable=False, index=True) # uber_go, uber_auto, uber_moto, ola_mini, ola_auto, rapido_bike, rapido_auto, rapido_cab, govt_metered_auto
    display_name = Column(String(100), nullable=False)
    vehicle_type = Column(String(30), nullable=False)          # cab, auto, bike
    base_fare = Column(Float, nullable=False)
    base_distance_km = Column(Float, default=1.0)
    per_km_rate = Column(Float, nullable=False)
    per_minute_rate = Column(Float, default=1.5)
    night_surcharge_pct = Column(Float, default=0.0)           # 25% for autos (11PM to 5AM)
    waiting_charge_per_min = Column(Float, default=0.75)
    minimum_fare = Column(Float, nullable=False)

class FareObservation(Base):
    __tablename__ = "fare_observations"

    id = Column(Integer, primary_key=True, index=True)
    provider_code = Column(String(50), nullable=False, index=True)
    category_code = Column(String(50), nullable=False, index=True)
    pickup_lat = Column(Float, nullable=False)
    pickup_lon = Column(Float, nullable=False)
    drop_lat = Column(Float, nullable=False)
    drop_lon = Column(Float, nullable=False)
    distance_km = Column(Float, nullable=False)
    duration_min = Column(Float, nullable=False)
    quoted_fare = Column(Float, nullable=False)
    surge_multiplier = Column(Float, default=1.0)
    hour_of_day = Column(Integer, nullable=False)
    day_of_week = Column(Integer, nullable=False)              # 0=Monday, 6=Sunday
    is_weekend = Column(Boolean, default=False)
    is_peak_hour = Column(Boolean, default=False)
    source = Column(String(50), default="OBSERVED")            # LIVE_QUOTE, OBSERVED, SYNTHETIC_CALIBRATED
    recorded_at = Column(DateTime, default=datetime.utcnow)
    classification = Column(String(50), nullable=True)
    verification_status = Column(String(20), nullable=True)
    verification_method = Column(String(50), nullable=True)
    quote_captured_at = Column(DateTime, nullable=True)
    ingested_at = Column(DateTime, nullable=True)
    quote_expires_at = Column(DateTime, nullable=True)
    evidence_uri = Column(String(500), nullable=True)
    evidence_sha256 = Column(String(64), nullable=True)
    collector_id = Column(String(100), nullable=True)
    collection_session_id = Column(String(100), nullable=True)
    provider_quote_id = Column(String(200), nullable=True)
    provenance_metadata = Column(Text, nullable=True)
    # Original displayed provider product; category_code remains the normalized registry key.
    provider_product_name = Column(String(120), nullable=True)
    currency = Column(String(10), nullable=True)
    fare_min = Column(Float, nullable=True)
    fare_max = Column(Float, nullable=True)
    fare_type = Column(String(10), nullable=True)  # EXACT or RANGE
    provider_distance_km = Column(Float, nullable=True)
    provider_duration_min = Column(Float, nullable=True)
    distance_source = Column(String(20), nullable=True)  # PROVIDER, SMARTWAY, UNKNOWN
    duration_source = Column(String(20), nullable=True)  # PROVIDER, SMARTWAY, UNKNOWN
    discount_amount = Column(Float, nullable=True)
    surge_displayed = Column(Boolean, nullable=True)
    duplicate_fingerprint = Column(String(64), nullable=True, index=True)


class FareObservationReview(Base):
    """Append-only review event; future status changes must be transactional."""
    __tablename__ = "fare_observation_reviews"

    id = Column(Integer, primary_key=True, index=True)
    observation_id = Column(Integer, ForeignKey("fare_observations.id"), nullable=False, index=True)
    previous_verification_status = Column(String(20), nullable=True)
    new_verification_status = Column(String(20), nullable=False)
    reviewer_identifier = Column(String(100), nullable=False)
    review_method = Column(String(50), nullable=False)
    reviewed_at = Column(DateTime, nullable=False)
    review_reason = Column(Text, nullable=True)
    evidence_checked = Column(Boolean, nullable=False, default=False)
    evidence_sha256_at_review = Column(String(64), nullable=True)

class UserPreference(Base):
    __tablename__ = "user_preferences"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(String(100), unique=True, index=True)
    max_walking_meters = Column(Integer, default=1200)
    max_budget_inr = Column(Float, default=500.0)
    preferred_mode = Column(String(50), default="all")         # all, public_only, cab_auto_only, mixed
    has_dmrc_smart_card = Column(Boolean, default=True)
    qualifies_for_pink_pass = Column(Boolean, default=False)   # Free DTC bus for women
    prioritize_accessibility = Column(Boolean, default=False)
    speed_vs_cost_priority = Column(String(50), default="best_overall") # fastest, cheapest, comfortable, best_overall, least_walking, least_transfers
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
