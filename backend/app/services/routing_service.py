import uuid
import logging
from datetime import datetime, timedelta, timezone
from typing import List, Dict, Any, Optional, Tuple
from sqlalchemy.orm import Session

from backend.app.schemas.schemas import (
    SearchRequest, SearchResponse, RouteOption, RouteLeg, ModeType,
    FareEstimate, FareSource, RoutePriority, TravelModeFilter, LocationInfo
)
from backend.app.services.transit_service import transit_service, haversine_distance_km
from backend.app.services.pricing_service import pricing_service
from backend.app.services.otd_bus_service import otd_bus_service
from backend.app.services.bus_route_catalog import find_route_stops_between
from backend.app.services.geometry_service import (
    get_leg_route_geometry, get_geometry_source, encode_polyline, haversine_distance_m,
    validate_geometry,
)
from backend.app.temporal import as_utc_aware

logger = logging.getLogger("smartway.routing")
logging.basicConfig(level=logging.INFO)

class RoutingService:
    # Small tolerance for independent geometry providers rounding/snap differences.
    ROUTE_COORDINATE_TOLERANCE_M = 50.0
    ACCESS_GEOMETRY_SOURCES = {"OLA_MAPS", "GOOGLE_ROUTES", "OSRM"}
    WALK_STATION_ACCESS_MAX_M = 2200.0
    WALK_STATION_EGRESS_MAX_M = 1500.0
    AUTO_STATION_ACCESS_MAX_M = 2000.0
    AUTO_STATION_EGRESS_MAX_M = 2000.0

    def __init__(self):
        self._route_result_cache: Dict[str, Tuple[datetime, SearchResponse]] = {}
        self._route_cache_ttl_seconds = 30.0

    @classmethod
    def _get_valid_access_geometry(
        cls,
        cache: Dict[Tuple[str, float, float, float, float], Optional[Tuple[float, float, str, List[List[float]]]]],
        origin_lat: float,
        origin_lon: float,
        dest_lat: float,
        dest_lon: float,
        mode: str,
    ) -> Optional[Tuple[float, float, str, List[List[float]]]]:
        """Get one validated, mode-appropriate access route per request key."""
        key = (mode, round(origin_lat, 5), round(origin_lon, 5), round(dest_lat, 5), round(dest_lon, 5))
        if key in cache:
            return cache[key]

        geometry = get_leg_route_geometry(origin_lat, origin_lon, dest_lat, dest_lon, mode)
        source = get_geometry_source(
            origin_lat, origin_lon, dest_lat, dest_lon, mode, resolve_if_missing=False
        )
        is_concourse_walk = (
            mode == "WALK" and haversine_distance_m(origin_lat, origin_lon, dest_lat, dest_lon) < 25.0
        )
        if (source not in cls.ACCESS_GEOMETRY_SOURCES and not is_concourse_walk) or not validate_geometry(
            geometry, origin_lat, origin_lon, dest_lat, dest_lon
        ):
            cache[key] = None
        else:
            cache[key] = geometry
        return cache[key]

    @classmethod
    def _get_access_geometry_within_limit(
        cls,
        cache: Dict[Tuple[str, float, float, float, float], Optional[Tuple[float, float, str, List[List[float]]]]],
        origin_lat: float,
        origin_lon: float,
        dest_lat: float,
        dest_lon: float,
        mode: str,
        max_distance_m: float,
    ) -> Optional[Tuple[float, float, str, List[List[float]]]]:
        geometry = cls._get_valid_access_geometry(
            cache, origin_lat, origin_lon, dest_lat, dest_lon, mode
        )
        if geometry is None or geometry[0] > max_distance_m:
            return None
        return geometry

    @staticmethod
    def _parse_departure_datetime(value: Optional[str]) -> datetime:
        if not value:
            return datetime.now(timezone.utc)
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
            return as_utc_aware(parsed)
        except (TypeError, ValueError):
            logger.warning("Invalid travel_datetime %r; using current UTC time", value)
            return datetime.now(timezone.utc)

    @classmethod
    def _route_is_connected(
        cls,
        route: RouteOption,
        origin_lat: float,
        origin_lon: float,
        dest_lat: float,
        dest_lon: float,
    ) -> bool:
        if not route.legs:
            return False
        first = route.legs[0].start_location
        last = route.legs[-1].end_location
        if haversine_distance_m(origin_lat, origin_lon, first.latitude, first.longitude) > cls.ROUTE_COORDINATE_TOLERANCE_M:
            return False
        if haversine_distance_m(dest_lat, dest_lon, last.latitude, last.longitude) > cls.ROUTE_COORDINATE_TOLERANCE_M:
            return False
        declared_connected = all(
            haversine_distance_m(
                previous.end_location.latitude,
                previous.end_location.longitude,
                current.start_location.latitude,
                current.start_location.longitude,
            ) <= cls.ROUTE_COORDINATE_TOLERANCE_M
            for previous, current in zip(route.legs, route.legs[1:])
        )
        if not declared_connected:
            return False
        # Declared station coordinates can agree while independently snapped
        # polylines leave a physical gap. Do not manufacture a connection.
        for previous, current in zip(route.legs, route.legs[1:]):
            if not previous.decoded_coordinates or not current.decoded_coordinates:
                return False
            try:
                if haversine_distance_m(
                    *previous.decoded_coordinates[-1], *current.decoded_coordinates[0]
                ) > cls.ROUTE_COORDINATE_TOLERANCE_M:
                    return False
            except (TypeError, ValueError, IndexError):
                return False
        return True

    @staticmethod
    def _route_geometry_is_valid(route: RouteOption) -> bool:
        return all(
            validate_geometry(
                (
                    leg.distance_meters,
                    leg.duration_seconds,
                    leg.encoded_polyline,
                    leg.decoded_coordinates,
                ),
                leg.start_location.latitude,
                leg.start_location.longitude,
                leg.end_location.latitude,
                leg.end_location.longitude,
            )
            for leg in route.legs
        )

    def _build_leg(
        self,
        route_id: str,
        seq: int,
        mode: ModeType,
        provider: str,
        start_name: str,
        start_lat: float,
        start_lon: float,
        end_name: str,
        end_lat: float,
        end_lon: float,
        fare: float,
        instructions: str,
        line_color: str,
        start_dt: datetime,
        vehicle_details: Optional[Dict[str, Any]] = None,
        custom_geom: Optional[Tuple[float, float, str, List[List[float]]]] = None,
        fare_estimate: Optional[FareEstimate] = None
    ) -> RouteLeg:
        """
        Constructs a standardized RouteLeg with verified geometry and timing.
        """
        vehicle_details = vehicle_details or {}

        if custom_geom:
            dist_m, dur_s, encoded_poly, decoded_coords = custom_geom
        else:
            geom_mode = mode.value
            dist_m, dur_s, encoded_poly, decoded_coords = get_leg_route_geometry(
                start_lat, start_lon, end_lat, end_lon, geom_mode
            )

        geometry_source = get_geometry_source(
            start_lat, start_lon, end_lat, end_lon, mode.value,
            resolve_if_missing=not bool(custom_geom))

        if mode == ModeType.METRO and custom_geom:
            geometry_source = "TRANSIT_STATION_COORDINATES"
            vehicle_details.setdefault(
                "geometry_status",
                "station-center coordinate path; rail-track geometry and station entrances unverified"
            )

        # Preserve provider geometry exactly; validation happens before a route
        # candidate is accepted and never rewrites provider endpoints.
        if mode == ModeType.AUTO:
            vehicle_details.setdefault("geometry_status", "shared-road approximation; mode-specific access unverified")
            vehicle_details.setdefault("geometry_profile", "driving/shared-road")
        elif mode == ModeType.BIKE:
            vehicle_details.setdefault("geometry_status", "bicycle profile when available; driving fallback may be shared-road approximation")
        elif mode == ModeType.WALK:
            vehicle_details.setdefault("geometry_profile", "pedestrian")
            vehicle_details.setdefault("access_status", "station-center or address access; entrance-level navigation unverified")

        end_dt = start_dt + timedelta(seconds=dur_s)

        if fare_estimate is not None:
            # Keep the pricing service's provenance, confidence and price band intact.
            leg_fare_est = fare_estimate.model_copy(deep=True)
        elif mode == ModeType.WALK:
            leg_fare_est = FareEstimate(
                fare_inr=0.0, range_min=0.0, range_max=0.0, confidence="High",
                source=FareSource.ESTIMATED_FALLBACK,
                data_freshness_desc="Zero-cost walking leg; geometry or duration may be estimated",
                details={"fare_provenance": "ZERO_COST_WALK"})
        elif mode in [ModeType.METRO, ModeType.BUS]:
            leg_fare_est = FareEstimate(
                fare_inr=round(fare, 1), range_min=round(fare, 1), range_max=round(fare, 1),
                confidence="High", source=FareSource.ESTIMATED_FALLBACK,
                data_freshness_desc=f"{provider} published tariff",
                details={"fare_provenance": "OFFICIAL_TARIFF"}, is_official_tariff=True)
        else:
            leg_fare_est = FareEstimate(
                fare_inr=round(fare, 1), range_min=round(fare * 0.88, 1),
                range_max=round(fare * 1.15, 1), confidence="Medium",
                source=FareSource.ESTIMATED_FALLBACK,
                data_freshness_desc=f"{provider} estimated fallback",
                details={"fare_provenance": "ESTIMATED_FALLBACK"})

        return RouteLeg(
            leg_id=f"{route_id}_leg_{seq}",
            sequence=seq,
            mode=mode,
            provider=provider,
            start_location=LocationInfo(name=start_name, latitude=round(start_lat, 6), longitude=round(start_lon, 6)),
            end_location=LocationInfo(name=end_name, latitude=round(end_lat, 6), longitude=round(end_lon, 6)),
            distance_meters=round(dist_m, 1),
            duration_seconds=round(dur_s, 1),
            fare=round(fare, 1),
            start_time=start_dt.strftime("%H:%M"),
            end_time=end_dt.strftime("%H:%M"),
            encoded_polyline=encoded_poly,
            decoded_coordinates=decoded_coords,
            vehicle_or_transit_details=vehicle_details,
            instructions=instructions,
            line_color=line_color,
            fare_estimate=leg_fare_est
            ,geometry_source=geometry_source
        )

    @staticmethod
    def _build_metro_fare_estimate(metro_journey: Dict[str, Any]) -> FareEstimate:
        provenance = metro_journey.get("fare_provenance", "DATABASE_CONFIGURED_ESTIMATE")
        data_status = metro_journey.get(
            "fare_data_status",
            "Metro fare estimate; tariff source and effective date unavailable",
        )
        return FareEstimate(
            fare_inr=metro_journey["fare_inr"],
            range_min=metro_journey["fare_inr"],
            range_max=metro_journey["fare_inr"],
            confidence="Low",
            source=FareSource.ESTIMATED_FALLBACK,
            data_freshness_desc=data_status,
            details={
                "fare_provenance": provenance,
                "fare_data_status": data_status,
            },
            is_official_tariff=False,
        )

    def _assemble_route(
        self,
        route_id: str,
        title: str,
        route_name: str,
        category_tag: str,
        summary_badges: List[str],
        legs: List[RouteLeg],
        fare_estimate: Optional[FareEstimate],
        direct_cab_fare: float,
        co2_saved_kg: float = 0.0,
        score: float = 0.0,
        is_recommended: bool = False
    ) -> RouteOption:
        """
        Assembles a RouteOption calculating all statistics strictly from the individual legs.
        Rule:
          walking_distance = sum(distance of all WALK legs)
          driving_distance = sum(distance of CAB, AUTO, BIKE legs)
          metro_distance = sum(distance of METRO legs)
          bus_distance = sum(distance of BUS legs)
          total_distance = sum(distance of all legs)
          total_fare = sum(fare of all legs)
          transfers = actual changes between motorized vehicle services
          motorized_legs_count = number of motorized legs
        """
        walking_m = sum(l.distance_meters for l in legs if l.mode == ModeType.WALK)
        driving_m = sum(l.distance_meters for l in legs if l.mode in [ModeType.CAB, ModeType.AUTO, ModeType.BIKE])
        metro_m = sum(l.distance_meters for l in legs if l.mode == ModeType.METRO)
        bus_m = sum(l.distance_meters for l in legs if l.mode == ModeType.BUS)
        total_m = sum(l.distance_meters for l in legs)

        total_fare = round(sum(l.fare for l in legs), 1)

        # Durations
        tot_dur_sec = sum(l.duration_seconds for l in legs)
        # Add transit transfer dwell buffer (e.g. 3 mins per transfer)
        motorized = [l for l in legs if l.mode in [ModeType.CAB, ModeType.AUTO, ModeType.BIKE, ModeType.METRO, ModeType.BUS]]
        motorized_count = len(motorized)

        # Routing owns transfers between separate motorized journey legs.
        # TransitService owns internal metro interchange duration and cost.
        external_transfer_count = max(0, motorized_count - 1)
        internal_interchange_count = sum(
            l.vehicle_or_transit_details.get("interchanges", 0)
            for l in legs if l.mode == ModeType.METRO
        )
        transfers = external_transfer_count + internal_interchange_count

        # Fixed allowance remains an estimate, not actual transit waiting.
        estimated_external_transfer_sec = external_transfer_count * 180.0
        estimated_internal_interchange_sec = internal_interchange_count * 180.0
        transfer_wait_sec = estimated_external_transfer_sec + estimated_internal_interchange_sec
        departure_time = legs[0].start_time if legs else datetime.now(timezone.utc).strftime("%H:%M")
        timeline_dt = datetime.strptime(departure_time, "%H:%M")
        motorized_seen = 0
        for index, leg in enumerate(legs):
            leg.start_time = timeline_dt.strftime("%H:%M")
            leg_end = timeline_dt + timedelta(seconds=leg.duration_seconds)
            leg.end_time = leg_end.strftime("%H:%M")
            timeline_dt = leg_end
            if leg.mode in [ModeType.CAB, ModeType.AUTO, ModeType.BIKE, ModeType.METRO, ModeType.BUS]:
                motorized_seen += 1
                if motorized_seen < motorized_count:
                    timeline_dt += timedelta(seconds=180.0)

        final_dur_sec = (timeline_dt - datetime.strptime(departure_time, "%H:%M")).total_seconds()
        final_dur_min = round(final_dur_sec / 60.0, 1)
        arrival_time = timeline_dt.strftime("%H:%M")

        paid_estimates = [l.fare_estimate for l in legs if l.fare > 0 and l.fare_estimate is not None]
        if paid_estimates:
            range_min = round(sum(max(0.0, e.range_min) for e in paid_estimates), 1)
            range_max = round(sum(max(0.0, e.range_max) for e in paid_estimates), 1)
            range_min = min(range_min, total_fare)
            range_max = max(range_max, total_fare)
            confidence_rank = {"Low": 0, "Medium": 1, "High": 2}
            least = min(paid_estimates, key=lambda e: confidence_rank.get(e.confidence, 0))
            route_confidence = least.confidence
            route_source = least.source
            route_details = {
                "range_policy": "sum_of_component_price_bands",
                "component_sources": [e.source.value for e in paid_estimates],
            }
            if len({e.source for e in paid_estimates}) == 1 and fare_estimate is not None:
                route_details.update(fare_estimate.details)
            freshness = least.data_freshness_desc
            official = all(e.is_official_tariff is True for e in paid_estimates)
        else:
            range_min = range_max = total_fare
            route_confidence = "High"
            route_source = FareSource.ESTIMATED_FALLBACK
            freshness = "Zero-cost route; travel time or geometry may be estimated"
            route_details = {"fare_provenance": "ZERO_COST_ROUTE"}
            official = False
        fare_est = FareEstimate(
            fare_inr=total_fare, range_min=range_min, range_max=range_max,
            confidence=route_confidence, source=route_source,
            data_freshness_desc=freshness, details=route_details,
            is_official_tariff=official)
        # Route-level provenance is exposed only when every paid component
        # agrees. Mixed-source routes retain provenance on their individual legs.
        if paid_estimates and len({
            (e.classification, e.verification_status, e.verification_method,
             e.quote_captured_at, e.quote_expires_at) for e in paid_estimates
        }) == 1:
            source_estimate = paid_estimates[0]
            fare_est.classification = source_estimate.classification
            fare_est.verification_status = source_estimate.verification_status
            fare_est.verification_method = source_estimate.verification_method
            fare_est.quote_captured_at = source_estimate.quote_captured_at
            fare_est.quote_expires_at = source_estimate.quote_expires_at

        savings = max(0.0, round(direct_cab_fare - total_fare, 1))
        geometry_warning = (
            "Contains synthetic, unverified, or station-coordinate component geometry"
            if any(leg.geometry_source in {"SYNTHETIC_CORRIDOR", "UNKNOWN", "TRANSIT_STATION_COORDINATES"} for leg in legs)
            else None
        )

        # Log individual leg statistics for verification
        logger.info(
            f"Route '{title}': legs={len(legs)}, motorized={motorized_count}, transfers={transfers}, "
            f"walk_m={walking_m}, drive_m={driving_m}, metro_m={metro_m}, bus_m={bus_m}, fare=₹{total_fare}, dur={final_dur_min}m"
        )

        return RouteOption(
            id=route_id,
            title=title,
            route_name=route_name,
            summary_badges=summary_badges,
            category_tag=category_tag,
            departure_time=departure_time,
            arrival_time=arrival_time,
            total_estimated_fare=total_fare,
            total_fare_inr=total_fare,
            fare_estimate=fare_est,
            direct_cab_savings_inr=savings,
            direct_cab_fare_inr=direct_cab_fare,
            total_journey_duration_min=final_dur_min,
            total_duration_min=final_dur_min,
            total_duration_seconds=final_dur_sec,
            walking_distance_meters=round(walking_m, 1),
            driving_distance_meters=round(driving_m, 1),
            metro_distance_meters=round(metro_m, 1),
            bus_distance_meters=round(bus_m, 1),
            total_distance_meters=round(total_m, 1),
            total_walking_km=round(walking_m / 1000.0, 3),
            transfer_count=transfers,
            motorized_legs_count=motorized_count,
            co2_saved_kg=round(co2_saved_kg, 2),
            score=score,
            is_recommended=is_recommended,
            warning=geometry_warning,
            estimated_transfer_time_seconds=transfer_wait_sec,
            estimated_external_transfer_time_seconds=estimated_external_transfer_sec,
            estimated_internal_interchange_time_seconds=estimated_internal_interchange_sec,
            legs=legs,
            segments=legs
        )

    def search_multimodal_routes(self, db: Session, req: SearchRequest) -> SearchResponse:
        start_time = datetime.now(timezone.utc)
        base_departure_dt = self._parse_departure_datetime(req.travel_datetime)

        # Resolve arbitrary coordinates dynamically
        o_name, o_lat, o_lon = req.resolve_pickup()
        d_name, d_lat, d_lon = req.resolve_dest()
        req.origin_name = o_name
        req.origin_lat = o_lat
        req.origin_lon = o_lon
        req.dest_name = d_name
        req.dest_lat = d_lat
        req.dest_lon = d_lon

        cache_key = (
            f"{round(req.origin_lat, 5)}|{round(req.origin_lon, 5)}|"
            f"{round(req.dest_lat, 5)}|{round(req.dest_lon, 5)}|"
            f"{req.mode_preference.value}|{req.priority.value}|"
            f"{req.passenger_count}|{req.max_walking_meters}|"
            f"{req.has_smart_card}|{req.pink_pass}|{req.wheelchair_accessible}|"
            f"{req.max_budget_inr}|{req.travel_datetime or ''}"
        )
        cached = self._route_result_cache.get(cache_key)
        if cached:
            cached_at, cached_result = cached
            if datetime.now(timezone.utc) - cached_at < timedelta(seconds=self._route_cache_ttl_seconds):
                return cached_result
            self._route_result_cache.pop(cache_key, None)

        # -------------------------------------------------------------
        # 1. Benchmark: Direct Cab (Uber Go)
        # -------------------------------------------------------------
        cab_dist_m, cab_dur_s, cab_poly, cab_coords = get_leg_route_geometry(
            req.origin_lat, req.origin_lon, req.dest_lat, req.dest_lon, "CAB"
        )
        cab_dist_km = round(cab_dist_m / 1000.0, 2)
        cab_dur_min = round(cab_dur_s / 60.0, 1)

        direct_cab_fare_est = pricing_service.get_ride_fare_estimate(
            db=db,
            provider_code="uber",
            category_code="uber_go",
            distance_km=cab_dist_km,
            duration_min=cab_dur_min,
            pickup_lat=req.origin_lat,
            pickup_lon=req.origin_lon,
            drop_lat=req.dest_lat,
            drop_lon=req.dest_lon,
            travel_dt=base_departure_dt
        )
        benchmark_fare = direct_cab_fare_est.fare_inr

        cab_leg = self._build_leg(
            route_id="benchmark_cab",
            seq=1,
            mode=ModeType.CAB,
            provider="Uber",
            start_name=req.origin_name,
            start_lat=req.origin_lat,
            start_lon=req.origin_lon,
            end_name=req.dest_name,
            end_lat=req.dest_lat,
            end_lon=req.dest_lon,
            fare=benchmark_fare,
            instructions=f"Take Uber Go directly from {req.origin_name} to {req.dest_name}",
            line_color="#0D9488",  # Teal solid for Cab/Auto
            start_dt=base_departure_dt,
            vehicle_details={"vehicle_type": "Cab", "category": "Uber Go"},
            custom_geom=(cab_dist_m, cab_dur_s, cab_poly, cab_coords),
            fare_estimate=direct_cab_fare_est
        )

        direct_cab_benchmark = self._assemble_route(
            route_id=str(uuid.uuid4())[:8],
            title="Direct Cab (Uber Go)",
            route_name="CAB",
            category_tag="DIRECT_CAB",
            summary_badges=["Direct Route", "Air Conditioned", "Door-to-Door"],
            legs=[cab_leg],
            fare_estimate=direct_cab_fare_est,
            direct_cab_fare=benchmark_fare,
            co2_saved_kg=0.0
        )

        generated_routes: List[RouteOption] = []
        metro_diagnostics = {
            "origin_station_candidates": 0,
            "destination_station_candidates": 0,
            "station_pairs_considered": 0,
            "same_station_rejected": 0,
            "disconnected_transit_pairs": 0,
            "walk_access_rejected": 0,
            "auto_access_rejected": 0,
            "metro_routes_generated": 0,
        }

        # -------------------------------------------------------------
        # 2. Direct On-Demand Options (Cab, Auto, Bike)
        # -------------------------------------------------------------
        if req.mode_preference in [TravelModeFilter.ALL, TravelModeFilter.CAB_AUTO_ONLY]:
            # Always include direct cab
            generated_routes.append(direct_cab_benchmark)

            # Direct Rapido Auto uses the provider's dedicated auto mode.
            # Do not apply a second synthetic duration multiplier.
            auto_dist_m, auto_duration_s, auto_poly, auto_coords = get_leg_route_geometry(
                req.origin_lat, req.origin_lon, req.dest_lat, req.dest_lon, "AUTO"
            )
            auto_dist_km = round(auto_dist_m / 1000.0, 2)
            auto_fare_est = pricing_service.get_ride_fare_estimate(
                db=db,
                provider_code="rapido",
                category_code="rapido_auto",
                distance_km=auto_dist_km,
                duration_min=round(auto_duration_s / 60.0, 1),
                pickup_lat=req.origin_lat,
                pickup_lon=req.origin_lon,
                drop_lat=req.dest_lat,
                drop_lon=req.dest_lon,
                travel_dt=base_departure_dt
            )
            auto_leg = self._build_leg(
                route_id=str(uuid.uuid4())[:8],
                seq=1,
                mode=ModeType.AUTO,
                provider="Rapido",
                start_name=req.origin_name,
                start_lat=req.origin_lat,
                start_lon=req.origin_lon,
                end_name=req.dest_name,
                end_lat=req.dest_lat,
                end_lon=req.dest_lon,
                fare=auto_fare_est.fare_inr,
                instructions=f"Book Rapido Auto from {req.origin_name} directly to {req.dest_name}",
                line_color="#0D9488",  # Teal solid for Auto
                start_dt=base_departure_dt,
                vehicle_details={"vehicle_type": "Auto", "category": "Rapido Auto"},
                custom_geom=(auto_dist_m, auto_duration_s, auto_poly, auto_coords),
                fare_estimate=auto_fare_est
            )
            generated_routes.append(self._assemble_route(
                route_id=str(uuid.uuid4())[:8],
                title="Direct Auto (Rapido Auto)",
                route_name="AUTO",
                category_tag="DIRECT_AUTO",
                summary_badges=["Direct Route", "Budget Friendly"],
                legs=[auto_leg],
                fare_estimate=auto_fare_est,
                direct_cab_fare=benchmark_fare,
                co2_saved_kg=round(cab_dist_km * 0.05, 2)
            ))

            # Direct Bike Taxi (for solo travelers and not wheelchair)
            if req.passenger_count == 1 and not req.wheelchair_accessible:
                bike_dist_m, bike_dur_s, bike_poly, bike_coords = get_leg_route_geometry(
                    req.origin_lat, req.origin_lon, req.dest_lat, req.dest_lon, "BIKE"
                )
                bike_fare_est = pricing_service.get_ride_fare_estimate(
                    db=db,
                    provider_code="rapido",
                    category_code="rapido_bike",
                    distance_km=round(bike_dist_m / 1000.0, 2),
                    duration_min=round(bike_dur_s / 60.0, 1),
                    pickup_lat=req.origin_lat,
                    pickup_lon=req.origin_lon,
                    drop_lat=req.dest_lat,
                    drop_lon=req.dest_lon,
                    travel_dt=base_departure_dt
                )
                bike_leg = self._build_leg(
                    route_id=str(uuid.uuid4())[:8],
                    seq=1,
                    mode=ModeType.BIKE,
                    provider="Rapido",
                    start_name=req.origin_name,
                    start_lat=req.origin_lat,
                    start_lon=req.origin_lon,
                    end_name=req.dest_name,
                    end_lat=req.dest_lat,
                    end_lon=req.dest_lon,
                    fare=bike_fare_est.fare_inr,
                    instructions=f"Take Rapido Bike Taxi from {req.origin_name} to {req.dest_name}",
                    line_color="#9333EA",  # Purple solid for Bike
                    start_dt=base_departure_dt,
                    vehicle_details={"vehicle_type": "Bike", "category": "Rapido Bike"},
                    custom_geom=(bike_dist_m, bike_dur_s, bike_poly, bike_coords),
                    fare_estimate=bike_fare_est
                )
                generated_routes.append(self._assemble_route(
                    route_id=str(uuid.uuid4())[:8],
                    title="Direct Bike Taxi (Rapido Bike)",
                    route_name="BIKE",
                    category_tag="DIRECT_BIKE",
                    summary_badges=["Fastest in Traffic", "Solo Rider"],
                    legs=[bike_leg],
                    fare_estimate=bike_fare_est,
                    direct_cab_fare=benchmark_fare,
                    co2_saved_kg=round(cab_dist_km * 0.09, 2)
                ))

        # -------------------------------------------------------------
        # 2b. Direct Walk (short trips) & Walk + Auto / Walk + Cab
        # -------------------------------------------------------------
        if req.mode_preference != TravelModeFilter.CAB_AUTO_ONLY and cab_dist_km <= 3.0:
            w_m, w_s, w_poly, w_coords = get_leg_route_geometry(
                req.origin_lat, req.origin_lon, req.dest_lat, req.dest_lon, "WALK"
            )
            if w_m <= 3500:
                free_fare_est = FareEstimate(
                    fare_inr=0.0,
                    range_min=0.0,
                    range_max=0.0,
                    confidence="High",
                    source=FareSource.ESTIMATED_FALLBACK,
                    fare_provenance="ZERO_FARE_WALK",
                    fare_data_status="verified ₹0 walking option",
                    is_official_tariff=True,
                )
                walk_leg = self._build_leg(
                    route_id="direct_walk",
                    seq=1,
                    mode=ModeType.WALK,
                    provider="Walking",
                    start_name=req.origin_name,
                    start_lat=req.origin_lat,
                    start_lon=req.origin_lon,
                    end_name=req.dest_name,
                    end_lat=req.dest_lat,
                    end_lon=req.dest_lon,
                    fare=0.0,
                    instructions=f"Walk {int(w_m)}m directly to {req.dest_name}",
                    line_color="#EA580C",
                    start_dt=base_departure_dt,
                    custom_geom=(w_m, w_s, w_poly, w_coords),
                    fare_estimate=free_fare_est,
                )
                generated_routes.append(self._assemble_route(
                    route_id=str(uuid.uuid4())[:8],
                    title="Direct Walk",
                    route_name="WALK",
                    category_tag="ECO_FRIENDLY",
                    summary_badges=["₹0 Free", "Zero Emissions", "Direct Walk"],
                    legs=[walk_leg],
                    fare_estimate=free_fare_est,
                    direct_cab_fare=benchmark_fare,
                    co2_saved_kg=round(cab_dist_km * 0.12, 2),
                ))

        if (
            req.mode_preference in [TravelModeFilter.ALL, TravelModeFilter.CAB_AUTO_ONLY, TravelModeFilter.MIXED]
            and cab_dist_km >= 1.5
            and len(cab_coords) >= 3
        ):
            cum_km = 0.0
            pickup_pt = None
            max_idx = max(1, len(cab_coords) // 2)
            for idx in range(1, max_idx + 1):
                cum_km += haversine_distance_km(
                    cab_coords[idx - 1][0], cab_coords[idx - 1][1],
                    cab_coords[idx][0], cab_coords[idx][1],
                )
                if cum_km >= 0.35:
                    pickup_pt = cab_coords[idx]
                    break
            if pickup_pt is None:
                pickup_pt = cab_coords[min(1, len(cab_coords) - 1)]

            p_lat, p_lon = float(pickup_pt[0]), float(pickup_pt[1])
            w_m, w_s, w_poly, w_coords = get_leg_route_geometry(
                req.origin_lat, req.origin_lon, p_lat, p_lon, "WALK"
            )
            if 120 <= w_m <= 800:
                pickup_label = "Main Road Pickup Point"
                t_pickup = base_departure_dt + timedelta(seconds=w_s)
                for mode_enum, provider_label, cat_code, title_label, r_name, color_hex, co2_factor in [
                    (ModeType.AUTO, "Uber Auto", "uber_auto", "Walk + Auto (Main Road Pickup)", "WALK + AUTO", "#0D9488", 0.05),
                    (ModeType.CAB, "Uber", "uber_go", "Walk + Cab (Main Road Pickup)", "WALK + CAB", "#0D9488", 0.01),
                ]:
                    r_m, r_s, r_poly, r_coords = get_leg_route_geometry(
                        p_lat, p_lon, req.dest_lat, req.dest_lon, mode_enum.value
                    )
                    r_km = round(r_m / 1000.0, 2)
                    r_min = round(r_s / 60.0, 1)
                    if r_km < 0.5:
                        continue
                    r_fare_est = pricing_service.get_ride_fare_estimate(
                        db=db,
                        provider_code="uber",
                        category_code=cat_code,
                        distance_km=r_km,
                        duration_min=r_min,
                        pickup_lat=p_lat,
                        pickup_lon=p_lon,
                        drop_lat=req.dest_lat,
                        drop_lon=req.dest_lon,
                        travel_dt=t_pickup,
                    )
                    w_leg = self._build_leg(
                        route_id=str(uuid.uuid4())[:8],
                        seq=1,
                        mode=ModeType.WALK,
                        provider="Walking",
                        start_name=req.origin_name,
                        start_lat=req.origin_lat,
                        start_lon=req.origin_lon,
                        end_name=pickup_label,
                        end_lat=p_lat,
                        end_lon=p_lon,
                        fare=0.0,
                        instructions=f"Walk {int(w_m)}m to {pickup_label} to save pickup wait",
                        line_color="#EA580C",
                        start_dt=base_departure_dt,
                        custom_geom=(w_m, w_s, w_poly, w_coords),
                    )
                    r_leg = self._build_leg(
                        route_id=str(uuid.uuid4())[:8],
                        seq=2,
                        mode=mode_enum,
                        provider=provider_label,
                        start_name=pickup_label,
                        start_lat=p_lat,
                        start_lon=p_lon,
                        end_name=req.dest_name,
                        end_lat=req.dest_lat,
                        end_lon=req.dest_lon,
                        fare=r_fare_est.fare_inr,
                        instructions=f"Take {provider_label} from {pickup_label} to {req.dest_name}",
                        line_color=color_hex,
                        start_dt=t_pickup,
                        vehicle_details={"vehicle_type": mode_enum.value.title(), "category": provider_label},
                        custom_geom=(r_m, r_s, r_poly, r_coords),
                        fare_estimate=r_fare_est,
                    )
                    generated_routes.append(self._assemble_route(
                        route_id=str(uuid.uuid4())[:8],
                        title=title_label,
                        route_name=r_name,
                        category_tag="CHEAPEST" if mode_enum == ModeType.AUTO else "BEST_OVERALL",
                        summary_badges=["Walk + Ride", "Faster Pickup"],
                        legs=[w_leg, r_leg],
                        fare_estimate=r_fare_est,
                        direct_cab_fare=benchmark_fare,
                        co2_saved_kg=round(cab_dist_km * co2_factor, 2),
                    ))

        # -------------------------------------------------------------
        # 3. Multimodal Routes (Metro, Bus, Hybrid First/Last Mile)
        # -------------------------------------------------------------
        if req.mode_preference in [TravelModeFilter.ALL, TravelModeFilter.PUBLIC_ONLY, TravelModeFilter.MIXED]:
            def _group_physical_stations(candidates, max_complexes=3):
                complexes = []
                by_coord = {}
                for stat, dist in candidates:
                    key = (round(float(stat.latitude), 4), round(float(stat.longitude), 4))
                    if key not in by_coord:
                        if len(complexes) >= max_complexes:
                            continue
                        by_coord[key] = []
                        complexes.append(by_coord[key])
                    by_coord[key].append((stat, dist))
                return complexes

            origin_complexes = _group_physical_stations(
                transit_service.find_nearest_stations(db, req.origin_lat, req.origin_lon, max_radius_km=7.5, limit=12)
            )
            dest_complexes = _group_physical_stations(
                transit_service.find_nearest_stations(db, req.dest_lat, req.dest_lon, max_radius_km=7.5, limit=12)
            )
            origin_stations = [group[0] for group in origin_complexes if group]
            dest_stations = [group[0] for group in dest_complexes if group]
            metro_diagnostics["origin_station_candidates"] = len(origin_complexes)
            metro_diagnostics["destination_station_candidates"] = len(dest_complexes)
            access_geometry_cache = {}

            for o_group in origin_complexes:
                for d_group in dest_complexes:
                    metro_diagnostics["station_pairs_considered"] += 1
                    best_pair = None
                    for o_cand, o_dist_cand in o_group:
                        for d_cand, d_dist_cand in d_group:
                            if o_cand.id == d_cand.id or (
                                o_cand.latitude == d_cand.latitude and o_cand.longitude == d_cand.longitude
                            ):
                                continue
                            candidate_journey = transit_service.plan_metro_journey(
                                db=db,
                                start_station=o_cand,
                                end_station=d_cand,
                                has_smart_card=req.has_smart_card,
                                is_off_peak=False
                            )
                            if not candidate_journey:
                                continue
                            rank = (candidate_journey["interchanges"], candidate_journey["duration_min"])
                            if best_pair is None or rank < best_pair[0]:
                                best_pair = (rank, o_cand, o_dist_cand, d_cand, d_dist_cand, candidate_journey)

                    if best_pair is None:
                        if any(
                            oc.id == dc.id or (oc.latitude == dc.latitude and oc.longitude == dc.longitude)
                            for oc, _ in o_group
                            for dc, _ in d_group
                        ):
                            metro_diagnostics["same_station_rejected"] += 1
                        else:
                            metro_diagnostics["disconnected_transit_pairs"] += 1
                        continue

                    _, o_stat, o_dist, d_stat, d_dist, metro_journey = best_pair

                    metro_segments = metro_journey.get("line_segments", [])
                    boarding_line = metro_segments[0]["line"] if metro_segments else o_stat.line_name
                    metro_dist_m = metro_journey["distance_km"] * 1000.0
                    metro_dur_s = metro_journey["duration_min"] * 60.0
                    metro_poly = encode_polyline(metro_journey["path_coords"])

                    # -------------------------------------------------------------
                    # SCENARIO 1: Walk + DMRC Metro + Walk
                    # (Acceptance Test 1: Both walking legs, metro leg, correct stats)
                    # -------------------------------------------------------------
                    w1_geom = self._get_access_geometry_within_limit(
                        access_geometry_cache, req.origin_lat, req.origin_lon,
                        o_stat.latitude, o_stat.longitude, "WALK", self.WALK_STATION_ACCESS_MAX_M
                    )
                    w2_geom = self._get_access_geometry_within_limit(
                        access_geometry_cache, d_stat.latitude, d_stat.longitude,
                        req.dest_lat, req.dest_lon, "WALK", self.WALK_STATION_ACCESS_MAX_M
                    )
                    if w1_geom and w2_geom:
                        w1_m, w1_s, w1_poly, w1_coords = w1_geom
                        w2_m, w2_s, w2_poly, w2_coords = w2_geom

                        t0 = base_departure_dt
                        leg1 = self._build_leg(
                            route_id=str(uuid.uuid4())[:8],
                            seq=1,
                            mode=ModeType.WALK,
                            provider="Walking",
                            start_name=req.origin_name,
                            start_lat=req.origin_lat,
                            start_lon=req.origin_lon,
                            end_name=f"{o_stat.name} Metro Station",
                            end_lat=o_stat.latitude,
                            end_lon=o_stat.longitude,
                            fare=0.0,
                            instructions=f"Walk {int(w1_m)}m to {o_stat.name} Metro Station",
                            line_color="#EA580C",  # Orange dashed for Walking
                            start_dt=t0,
                            vehicle_details={"pedestrian_type": "Station Access Walk"},
                            custom_geom=(w1_m, w1_s, w1_poly, w1_coords)
                        )

                        t1 = t0 + timedelta(seconds=w1_s)
                        leg2 = self._build_leg(
                            route_id=str(uuid.uuid4())[:8],
                            seq=2,
                            mode=ModeType.METRO,
                            provider="DMRC",
                            start_name=f"{o_stat.name} Metro Station",
                            start_lat=o_stat.latitude,
                            start_lon=o_stat.longitude,
                            end_name=f"{d_stat.name} Metro Station",
                            end_lat=d_stat.latitude,
                            end_lon=d_stat.longitude,
                            fare=metro_journey["fare_inr"],
                            instructions=f"Board {boarding_line} Line from {o_stat.name} to {d_stat.name} ({metro_journey['station_count']} stations, {metro_journey['interchanges']} line transfer)",
                            line_color="#2563EB",  # Blue solid for Metro
                            start_dt=t1,
                            vehicle_details={
                                "line_name": boarding_line,
                                "line_color": o_stat.line_color,
                                "station_count": metro_journey["station_count"],
                                "interchanges": metro_journey["interchanges"],
                                "interchange_stations": metro_journey["interchange_stations"],
                                "line_segments": metro_journey["line_segments"],
                                "estimated_in_vehicle_duration_seconds": metro_journey["estimated_in_vehicle_duration_min"] * 60.0,
                                "estimated_internal_interchange_duration_seconds": metro_journey["estimated_internal_interchange_duration_min"] * 60.0,
                                "duration_status": metro_journey["duration_status"],
                                "stations": metro_journey["line_segments"][0].get("stations", []) if metro_journey["line_segments"] else []
                            },
                            custom_geom=(metro_dist_m, metro_dur_s, metro_poly, metro_journey["path_coords"])
                        )

                        t2 = t1 + timedelta(seconds=metro_dur_s)
                        leg3 = self._build_leg(
                            route_id=str(uuid.uuid4())[:8],
                            seq=3,
                            mode=ModeType.WALK,
                            provider="Walking",
                            start_name=f"{d_stat.name} Metro Station",
                            start_lat=d_stat.latitude,
                            start_lon=d_stat.longitude,
                            end_name=req.dest_name,
                            end_lat=req.dest_lat,
                            end_lon=req.dest_lon,
                            fare=0.0,
                            instructions=f"Walk {int(w2_m)}m from {d_stat.name} to {req.dest_name}",
                            line_color="#EA580C",  # Orange dashed for Walking
                            start_dt=t2,
                            vehicle_details={"pedestrian_type": "Destination Egress Walk"},
                            custom_geom=(w2_m, w2_s, w2_poly, w2_coords)
                        )

                        metro_est = self._build_metro_fare_estimate(metro_journey)
                        leg2.fare_estimate = metro_est

                        generated_routes.append(self._assemble_route(
                            route_id=str(uuid.uuid4())[:8],
                            title="Walk + DMRC Metro + Walk",
                            route_name="WALK + METRO + WALK",
                            category_tag="CHEAPEST",
                            summary_badges=["100% Eco-Friendly", "Maximum Savings", f"Only ₹{int(metro_journey['fare_inr'])}"],
                            legs=[leg1, leg2, leg3],
                            fare_estimate=metro_est,
                            direct_cab_fare=benchmark_fare,
                            co2_saved_kg=round(cab_dist_km * 0.14, 2)
                        ))
                        metro_diagnostics["metro_routes_generated"] += 1
                    else:
                        metro_diagnostics["walk_access_rejected"] += 1

                    # -------------------------------------------------------------
                    # SCENARIO 2: Auto + DMRC Metro + Walk
                    # (Acceptance Test 3: Auto road + Metro + Walk, correct fare & walk)
                    # -------------------------------------------------------------
                    auto_access_geom = self._get_access_geometry_within_limit(
                        access_geometry_cache, req.origin_lat, req.origin_lon,
                        o_stat.latitude, o_stat.longitude, "AUTO", self.AUTO_STATION_ACCESS_MAX_M
                    )
                    walk_egress_geom = self._get_access_geometry_within_limit(
                        access_geometry_cache, d_stat.latitude, d_stat.longitude,
                        req.dest_lat, req.dest_lon, "WALK", self.WALK_STATION_EGRESS_MAX_M
                    )
                    if auto_access_geom and walk_egress_geom:
                        a_dist_m, a_dur_s, a_poly, a_coords = auto_access_geom
                        auto_dist_km = round(a_dist_m / 1000.0, 2)
                        auto_dur_min = round(a_dur_s / 60.0, 1)

                        fm_fare_est = pricing_service.get_ride_fare_estimate(
                            db, "rapido", "rapido_auto", auto_dist_km, auto_dur_min,
                            req.origin_lat, req.origin_lon, o_stat.latitude, o_stat.longitude,
                            travel_dt=base_departure_dt
                        )

                        w2_m, w2_s, w2_poly, w2_coords = walk_egress_geom

                        t0 = base_departure_dt
                        leg1 = self._build_leg(
                            route_id=str(uuid.uuid4())[:8],
                            seq=1,
                            mode=ModeType.AUTO,
                            provider="Rapido",
                            start_name=req.origin_name,
                            start_lat=req.origin_lat,
                            start_lon=req.origin_lon,
                            end_name=f"{o_stat.name} Metro Station",
                            end_lat=o_stat.latitude,
                            end_lon=o_stat.longitude,
                            fare=fm_fare_est.fare_inr,
                            instructions=f"Take Rapido Auto to {o_stat.name} Metro Station ({auto_dist_km} km)",
                            line_color="#0D9488",  # Teal solid for Auto
                            start_dt=t0,
                            vehicle_details={"vehicle_type": "Auto", "category": "Rapido Auto"},
                            custom_geom=(a_dist_m, a_dur_s, a_poly, a_coords)
                        )

                        t1 = t0 + timedelta(seconds=a_dur_s)
                        leg2 = self._build_leg(
                            route_id=str(uuid.uuid4())[:8],
                            seq=2,
                            mode=ModeType.METRO,
                            provider="DMRC",
                            start_name=f"{o_stat.name} Metro Station",
                            start_lat=o_stat.latitude,
                            start_lon=o_stat.longitude,
                            end_name=f"{d_stat.name} Metro Station",
                            end_lat=d_stat.latitude,
                            end_lon=d_stat.longitude,
                            fare=metro_journey["fare_inr"],
                            instructions=f"Board Metro from {o_stat.name} to {d_stat.name} ({metro_journey['station_count']} stops)",
                            line_color="#2563EB",  # Blue solid for Metro
                            start_dt=t1,
                            vehicle_details={
                                "line_name": boarding_line,
                                "station_count": metro_journey["station_count"],
                                "interchanges": metro_journey["interchanges"],
                                "interchange_stations": metro_journey["interchange_stations"],
                                "line_segments": metro_journey["line_segments"],
                                "estimated_in_vehicle_duration_seconds": metro_journey["estimated_in_vehicle_duration_min"] * 60.0,
                                "estimated_internal_interchange_duration_seconds": metro_journey["estimated_internal_interchange_duration_min"] * 60.0,
                                "duration_status": metro_journey["duration_status"]
                            },
                            custom_geom=(metro_dist_m, metro_dur_s, metro_poly, metro_journey["path_coords"])
                        )

                        t2 = t1 + timedelta(seconds=metro_dur_s)
                        leg3 = self._build_leg(
                            route_id=str(uuid.uuid4())[:8],
                            seq=3,
                            mode=ModeType.WALK,
                            provider="Walking",
                            start_name=f"{d_stat.name} Metro Station",
                            start_lat=d_stat.latitude,
                            start_lon=d_stat.longitude,
                            end_name=req.dest_name,
                            end_lat=req.dest_lat,
                            end_lon=req.dest_lon,
                            fare=0.0,
                            instructions=f"Walk {int(w2_m)}m to {req.dest_name}",
                            line_color="#EA580C",  # Orange dashed for Walking
                            start_dt=t2,
                            vehicle_details={"pedestrian_type": "Destination Egress Walk"},
                            custom_geom=(w2_m, w2_s, w2_poly, w2_coords)
                        )

                        metro_est = self._build_metro_fare_estimate(metro_journey)
                        leg1.fare_estimate = fm_fare_est
                        leg2.fare_estimate = metro_est

                        generated_routes.append(self._assemble_route(
                            route_id=str(uuid.uuid4())[:8],
                            title=f"Auto → Metro ({o_stat.name}) → Walk",
                            route_name="AUTO + METRO + WALK",
                            category_tag="BEST_OVERALL",
                            summary_badges=["Smart Multimodal", "Avoid Highway Jams"],
                            legs=[leg1, leg2, leg3],
                            fare_estimate=None,
                            direct_cab_fare=benchmark_fare,
                            co2_saved_kg=round(cab_dist_km * 0.11, 2)
                        ))
                        metro_diagnostics["metro_routes_generated"] += 1
                    else:
                        if not auto_access_geom:
                            metro_diagnostics["auto_access_rejected"] += 1
                        if not walk_egress_geom:
                            metro_diagnostics["walk_access_rejected"] += 1

                    # -------------------------------------------------------------
                    # SCENARIO 3: Walk + Metro + Last-Mile Auto/Cab
                    # -------------------------------------------------------------
                    walk_access_geom = self._get_access_geometry_within_limit(
                        access_geometry_cache, req.origin_lat, req.origin_lon,
                        o_stat.latitude, o_stat.longitude, "WALK", self.WALK_STATION_EGRESS_MAX_M
                    )
                    auto_egress_geom = self._get_access_geometry_within_limit(
                        access_geometry_cache, d_stat.latitude, d_stat.longitude,
                        req.dest_lat, req.dest_lon, "AUTO", self.AUTO_STATION_EGRESS_MAX_M
                    )
                    if walk_access_geom and auto_egress_geom:
                        w1_m, w1_s, w1_poly, w1_coords = walk_access_geom
                        lm_dist_m, lm_dur_s, lm_poly, lm_coords = auto_egress_geom
                        lm_dist_km = round(lm_dist_m / 1000.0, 2)
                        lm_dur_min = round(lm_dur_s / 60.0, 1)

                        lm_fare_est = pricing_service.get_ride_fare_estimate(
                            db, "rapido", "rapido_auto", lm_dist_km, lm_dur_min,
                            d_stat.latitude, d_stat.longitude, req.dest_lat, req.dest_lon,
                            travel_dt=base_departure_dt
                        )

                        t0 = base_departure_dt
                        leg1 = self._build_leg(
                            route_id=str(uuid.uuid4())[:8],
                            seq=1,
                            mode=ModeType.WALK,
                            provider="Walking",
                            start_name=req.origin_name,
                            start_lat=req.origin_lat,
                            start_lon=req.origin_lon,
                            end_name=f"{o_stat.name} Metro Station",
                            end_lat=o_stat.latitude,
                            end_lon=o_stat.longitude,
                            fare=0.0,
                            instructions=f"Walk {int(w1_m)}m to {o_stat.name} Metro Station",
                            line_color="#EA580C",
                            start_dt=t0,
                            vehicle_details={"pedestrian_type": "Origin Access Walk"},
                            custom_geom=(w1_m, w1_s, w1_poly, w1_coords)
                        )

                        t1 = t0 + timedelta(seconds=w1_s)
                        leg2 = self._build_leg(
                            route_id=str(uuid.uuid4())[:8],
                            seq=2,
                            mode=ModeType.METRO,
                            provider="DMRC",
                            start_name=f"{o_stat.name} Metro Station",
                            start_lat=o_stat.latitude,
                            start_lon=o_stat.longitude,
                            end_name=f"{d_stat.name} Metro Station",
                            end_lat=d_stat.latitude,
                            end_lon=d_stat.longitude,
                            fare=metro_journey["fare_inr"],
                            instructions=f"Ride {boarding_line} Line from {o_stat.name} to {d_stat.name}",
                            line_color="#2563EB",
                            start_dt=t1,
                            vehicle_details={
                                "line_name": boarding_line,
                                "station_count": metro_journey["station_count"],
                                "interchanges": metro_journey["interchanges"],
                                "line_segments": metro_journey["line_segments"],
                                "interchange_stations": metro_journey["interchange_stations"],
                                "estimated_in_vehicle_duration_seconds": metro_journey["estimated_in_vehicle_duration_min"] * 60.0,
                                "estimated_internal_interchange_duration_seconds": metro_journey["estimated_internal_interchange_duration_min"] * 60.0,
                                "duration_status": metro_journey["duration_status"],
                            },
                            custom_geom=(metro_dist_m, metro_dur_s, metro_poly, metro_journey["path_coords"])
                        )

                        t2 = t1 + timedelta(seconds=metro_dur_s)
                        leg3 = self._build_leg(
                            route_id=str(uuid.uuid4())[:8],
                            seq=3,
                            mode=ModeType.AUTO,
                            provider="Rapido",
                            start_name=f"{d_stat.name} Metro Station",
                            start_lat=d_stat.latitude,
                            start_lon=d_stat.longitude,
                            end_name=req.dest_name,
                            end_lat=req.dest_lat,
                            end_lon=req.dest_lon,
                            fare=lm_fare_est.fare_inr,
                            instructions=f"Take Rapido Auto from {d_stat.name} to {req.dest_name}",
                            line_color="#0D9488",
                            start_dt=t2,
                            vehicle_details={"vehicle_type": "Auto"},
                            custom_geom=(lm_dist_m, lm_dur_s, lm_poly, lm_coords)
                        )

                        metro_est = self._build_metro_fare_estimate(metro_journey)
                        leg2.fare_estimate = metro_est
                        leg3.fare_estimate = lm_fare_est

                        generated_routes.append(self._assemble_route(
                            route_id=str(uuid.uuid4())[:8],
                            title=f"Walk + Metro + Auto ({d_stat.name})",
                            route_name="WALK + METRO + AUTO",
                            category_tag="MOST_COMFORTABLE",
                            summary_badges=["High Comfort", "Drop-Off at Door"],
                            legs=[leg1, leg2, leg3],
                            fare_estimate=None,
                            direct_cab_fare=benchmark_fare,
                            co2_saved_kg=round(cab_dist_km * 0.10, 2)
                        ))
                        metro_diagnostics["metro_routes_generated"] += 1
                    else:
                        if not walk_access_geom:
                            metro_diagnostics["walk_access_rejected"] += 1
                        if not auto_egress_geom:
                            metro_diagnostics["auto_access_rejected"] += 1

            # -------------------------------------------------------------
            # SCENARIO 4: Direct DTC journey from local GTFS trip sequences
            #             + Live Delhi OTD GPS Bus Intelligence
            # -------------------------------------------------------------
            live_bus = None
            live_corridor_kmh = None
            if db is not None:
                try:
                    live_bus = otd_bus_service.get_nearest_live_bus_summary(req.origin_lat, req.origin_lon)
                    live_corridor_kmh = otd_bus_service.get_corridor_bus_speed_kmh(
                        req.origin_lat, req.origin_lon, req.dest_lat, req.dest_lon
                    )
                except Exception as exc:
                    logger.debug("OTD live bus telemetry unavailable: %s", exc)

            direct_bus = transit_service.find_direct_bus_journey(
                db,
                req.origin_lat,
                req.origin_lon,
                req.dest_lat,
                req.dest_lon,
                max_radius_km=self.WALK_STATION_ACCESS_MAX_M / 1000.0,
            )
            if direct_bus:
                b_origin = direct_bus["origin_stop"]
                b_destination = direct_bus["destination_stop"]
                route_numbers = direct_bus["route_numbers"]
                w1 = self._get_access_geometry_within_limit(
                    access_geometry_cache, req.origin_lat, req.origin_lon,
                    b_origin.latitude, b_origin.longitude, "WALK", self.WALK_STATION_ACCESS_MAX_M
                )
                w2 = self._get_access_geometry_within_limit(
                    access_geometry_cache, b_destination.latitude, b_destination.longitude,
                    req.dest_lat, req.dest_lon, "WALK", self.WALK_STATION_ACCESS_MAX_M
                )
                bus_geom = self._get_valid_access_geometry(
                    access_geometry_cache, b_origin.latitude, b_origin.longitude,
                    b_destination.latitude, b_destination.longitude, "BUS"
                )
                if w1 and w2 and bus_geom:
                    w1_m, w1_s, w1_poly, w1_coords = w1
                    w2_m, w2_s, w2_poly, w2_coords = w2
                    bus_m, bus_s, bus_poly, bus_coords = bus_geom
                    route_distance_km = bus_m / 1000.0
                    eff_bus_s = (
                        max(bus_s, (route_distance_km / live_corridor_kmh) * 3600.0)
                        if live_corridor_kmh
                        else bus_s
                    )
                    bus_fare, bus_desc = transit_service.calculate_dtc_bus_fare(
                        db, route_distance_km, is_ac=True,
                        qualifies_pink_pass=req.pink_pass
                    )
                    bus_freshness = (
                        f"DTC local fare slab + Delhi OTD Live GPS ({live_corridor_kmh} km/h corridor avg)"
                        if (live_bus and live_corridor_kmh)
                        else "DTC fare estimate from local fare slabs; route tariff not independently verified"
                    )
                    bus_fare_estimate = FareEstimate(
                        fare_inr=bus_fare,
                        range_min=bus_fare,
                        range_max=bus_fare,
                        confidence="Low",
                        source=FareSource.ESTIMATED_FALLBACK,
                        data_freshness_desc=bus_freshness,
                        details={
                            "fare_provenance": "LOCAL_DATABASE_FARE_SLAB",
                            "fare_data_status": "estimated; not a verified live or official fare quote",
                            "route_numbers": route_numbers,
                        },
                        is_official_tariff=False,
                    )
                    bus_details = {
                        "bus_route": ", ".join(route_numbers),
                        "bus_no": route_numbers[0] if route_numbers else None,
                        "boarding_stop": b_origin.name,
                        "destination_stop": b_destination.name,
                        "intermediate_stops": direct_bus["intermediate_stops"],
                        "one_delhi_qr_fare": round(bus_fare * 0.9, 1) if bus_fare > 0 else 0.0,
                        "duration_status": (
                            f"Delhi OTD live corridor speed ({live_corridor_kmh} km/h)"
                            if live_corridor_kmh
                            else "estimated road duration; no live bus schedule"
                        ),
                        "fare_status": "estimated local fare slab",
                    }
                    bus_badges = ["Estimated DTC Journey", "Direct verified route number"]
                    if live_bus:
                        bus_details.update({
                            "live_tracking": True,
                            "bus_registration": live_bus["nearest_bus_reg"],
                            "live_distance_m": live_bus["distance_m"],
                            "live_eta_min": live_bus["eta_min"],
                            "active_buses_in_area": live_bus["active_buses_count"],
                            "data_source": live_bus["data_source"],
                        })
                        bus_badges.append(f"Live: {live_bus['nearest_bus_reg']} (~{live_bus['eta_min']}m)")

                    t0 = base_departure_dt
                    leg1 = self._build_leg(
                        route_id=str(uuid.uuid4())[:8], seq=1, mode=ModeType.WALK,
                        provider="Walking", start_name=req.origin_name,
                        start_lat=req.origin_lat, start_lon=req.origin_lon,
                        end_name=b_origin.name, end_lat=b_origin.latitude,
                        end_lon=b_origin.longitude, fare=0.0,
                        instructions=f"Walk {int(w1_m)}m to {b_origin.name}",
                        line_color="#EA580C", start_dt=t0,
                        custom_geom=(w1_m, w1_s, w1_poly, w1_coords),
                    )
                    t1 = t0 + timedelta(seconds=w1_s)
                    leg2 = self._build_leg(
                        route_id=str(uuid.uuid4())[:8], seq=2, mode=ModeType.BUS,
                        provider="DTC", start_name=b_origin.name,
                        start_lat=b_origin.latitude, start_lon=b_origin.longitude,
                        end_name=b_destination.name,
                        end_lat=b_destination.latitude, end_lon=b_destination.longitude,
                        fare=bus_fare,
                        instructions=f"Board verified DTC route(s) {', '.join(route_numbers)}",
                        line_color="#DC2626", start_dt=t1,
                        vehicle_details=bus_details,
                        custom_geom=(bus_m, eff_bus_s, bus_poly, bus_coords),
                        fare_estimate=bus_fare_estimate,
                    )
                    t2 = t1 + timedelta(seconds=eff_bus_s)
                    leg3 = self._build_leg(
                        route_id=str(uuid.uuid4())[:8], seq=3, mode=ModeType.WALK,
                        provider="Walking", start_name=b_destination.name,
                        start_lat=b_destination.latitude, start_lon=b_destination.longitude,
                        end_name=req.dest_name, end_lat=req.dest_lat,
                        end_lon=req.dest_lon, fare=0.0,
                        instructions=f"Walk {int(w2_m)}m to {req.dest_name}",
                        line_color="#EA580C", start_dt=t2,
                        custom_geom=(w2_m, w2_s, w2_poly, w2_coords),
                    )
                    generated_routes.append(self._assemble_route(
                        route_id=str(uuid.uuid4())[:8],
                        title=f"Estimated DTC Journey ({', '.join(route_numbers)})",
                        route_name="WALK + DTC BUS + WALK",
                        category_tag="DTC_BUS",
                        summary_badges=bus_badges,
                        legs=[leg1, leg2, leg3],
                        fare_estimate=bus_fare_estimate,
                        direct_cab_fare=benchmark_fare,
                        co2_saved_kg=round(cab_dist_km * 0.12, 2),
                    ))
            elif db is not None:
                # Fallback to seeded Delhi bus stops + live Delhi OTD GPS bus tracking
                bus_dist_m, bus_dur_s, bus_poly, bus_coords = get_leg_route_geometry(
                    req.origin_lat, req.origin_lon, req.dest_lat, req.dest_lon, "BUS"
                )
                bus_km = round(bus_dist_m / 1000.0, 2)
                bus_fare, bus_desc = transit_service.calculate_dtc_bus_fare(
                    db, bus_km, is_ac=True, qualifies_pink_pass=req.pink_pass
                )
                eff_bus_dur_s = (
                    max(bus_dur_s, (bus_km / live_corridor_kmh) * 3600.0)
                    if live_corridor_kmh
                    else bus_dur_s * 1.25
                )

                assigned_bus_no = None
                orig_stops = transit_service.find_nearest_bus_stops(db, req.origin_lat, req.origin_lon, max_radius_km=10.0, limit=3)
                dest_stops = transit_service.find_nearest_bus_stops(db, req.dest_lat, req.dest_lon, max_radius_km=10.0, limit=3)
                if orig_stops and dest_stops:
                    orig_routes = [r.strip() for r in (orig_stops[0][0].routes_serviced or "").split(",") if r.strip()]
                    dest_routes_all = {
                        r.strip()
                        for ds, _ in dest_stops
                        for r in (ds.routes_serviced or "").split(",")
                        if r.strip()
                    }
                    common = [r for r in orig_routes if r in dest_routes_all]
                    if common:
                        assigned_bus_no = common[0]
                if not assigned_bus_no and orig_stops:
                    orig_routes = [r.strip() for r in (orig_stops[0][0].routes_serviced or "").split(",") if r.strip()]
                    if orig_routes:
                        assigned_bus_no = orig_routes[0]
                if not assigned_bus_no:
                    assigned_bus_no = "534"

                bus_badges = [f"Bus No. {assigned_bus_no}", "DTC AC Low Floor"]
                if live_bus:
                    bus_badges.append(f"Live: {live_bus['nearest_bus_reg']}")
                    bus_badges.append(f"ETA {live_bus['eta_min']}m away")
                elif req.pink_pass:
                    bus_badges.append("Pink Pass ₹0")
                else:
                    bus_badges.append("Budget Choice")

                bus_veh_details: Dict[str, Any] = {
                    "bus_type": "DTC AC Low-Floor",
                    "bus_route": f"Route {assigned_bus_no}",
                    "bus_no": assigned_bus_no,
                    "category": f"Bus {assigned_bus_no}",
                    "fare_tier": bus_desc,
                    "one_delhi_qr_fare": round(bus_fare * 0.9, 1) if bus_fare > 0 else 0.0,
                }
                catalog_stops = find_route_stops_between(
                    assigned_bus_no, req.origin_lat, req.origin_lon, req.dest_lat, req.dest_lon
                )
                if catalog_stops:
                    bus_veh_details.update(catalog_stops)
                if live_bus:
                    bus_veh_details.update({
                        "live_tracking": True,
                        "bus_registration": live_bus["nearest_bus_reg"],
                        "bus_route_id": live_bus["nearest_route_id"],
                        "live_distance_m": live_bus["distance_m"],
                        "live_eta_min": live_bus["eta_min"],
                        "active_buses_in_area": live_bus["active_buses_count"],
                        "data_source": live_bus["data_source"],
                    })

                bus_freshness = (
                    f"Delhi OTD Live GPS ({live_corridor_kmh} km/h corridor avg)"
                    if (live_bus and live_corridor_kmh)
                    else ("Delhi OTD Live GPS Feed (Real-Time)" if live_bus else "DTC local fare slab estimate")
                )
                ac_bus_est = FareEstimate(
                    fare_inr=bus_fare,
                    range_min=bus_fare,
                    range_max=bus_fare,
                    confidence="Low",
                    source=FareSource.ESTIMATED_FALLBACK,
                    data_freshness_desc=bus_freshness,
                    details={"fare_provenance": "LOCAL_DATABASE_FARE_SLAB", "bus_no": assigned_bus_no},
                    is_official_tariff=False,
                )
                bus_leg = self._build_leg(
                    route_id=str(uuid.uuid4())[:8], seq=1, mode=ModeType.BUS, provider="DTC",
                    start_name=req.origin_name, start_lat=req.origin_lat, start_lon=req.origin_lon,
                    end_name=req.dest_name, end_lat=req.dest_lat, end_lon=req.dest_lon,
                    fare=bus_fare,
                    instructions=f"Take DTC AC Bus (Route {assigned_bus_no}) from {req.origin_name} to {req.dest_name}"
                    + (f" (Live Bus {live_bus['nearest_bus_reg']} ~{live_bus['eta_min']}m away)" if live_bus else ""),
                    line_color="#DC2626", start_dt=base_departure_dt,
                    vehicle_details=bus_veh_details,
                    custom_geom=(bus_dist_m, eff_bus_dur_s, bus_poly, bus_coords),
                    fare_estimate=ac_bus_est,
                )
                generated_routes.append(self._assemble_route(
                    route_id=str(uuid.uuid4())[:8],
                    title=f"DTC AC City Bus (Route {assigned_bus_no})",
                    route_name="DTC BUS",
                    category_tag="DTC_BUS",
                    summary_badges=bus_badges,
                    legs=[bus_leg],
                    fare_estimate=ac_bus_est,
                    direct_cab_fare=benchmark_fare,
                    co2_saved_kg=round(bus_km * 0.12, 2),
                ))

                non_ac_fare, non_ac_desc = transit_service.calculate_dtc_bus_fare(
                    db, bus_km, is_ac=False, qualifies_pink_pass=req.pink_pass
                )
                if not req.pink_pass and non_ac_fare < bus_fare:
                    non_ac_badges = [f"Bus No. {assigned_bus_no}", "Non-AC / Cluster", "Cheapest Bus"]
                    if live_bus:
                        non_ac_badges.append(f"Live: {live_bus['nearest_bus_reg']}")
                    non_ac_veh = dict(bus_veh_details)
                    non_ac_veh["bus_type"] = "DTC Non-AC / Cluster"
                    non_ac_veh["fare_tier"] = non_ac_desc
                    non_ac_veh["one_delhi_qr_fare"] = round(non_ac_fare * 0.9, 1) if non_ac_fare > 0 else 0.0
                    non_ac_est = FareEstimate(
                        fare_inr=non_ac_fare,
                        range_min=non_ac_fare,
                        range_max=non_ac_fare,
                        confidence="Low",
                        source=FareSource.ESTIMATED_FALLBACK,
                        data_freshness_desc=bus_freshness,
                        details={"fare_provenance": "LOCAL_DATABASE_FARE_SLAB", "bus_no": assigned_bus_no},
                        is_official_tariff=False,
                    )
                    non_ac_leg = self._build_leg(
                        route_id=str(uuid.uuid4())[:8], seq=1, mode=ModeType.BUS, provider="DTC",
                        start_name=req.origin_name, start_lat=req.origin_lat, start_lon=req.origin_lon,
                        end_name=req.dest_name, end_lat=req.dest_lat, end_lon=req.dest_lon,
                        fare=non_ac_fare,
                        instructions=f"Take DTC Non-AC / Cluster Bus (Route {assigned_bus_no}) from {req.origin_name} to {req.dest_name}"
                        + (f" (Live Bus {live_bus['nearest_bus_reg']} ~{live_bus['eta_min']}m away)" if live_bus else ""),
                        line_color="#16A34A", start_dt=base_departure_dt,
                        vehicle_details=non_ac_veh,
                        custom_geom=(bus_dist_m, eff_bus_dur_s, bus_poly, bus_coords),
                        fare_estimate=non_ac_est,
                    )
                    generated_routes.append(self._assemble_route(
                        route_id=str(uuid.uuid4())[:8],
                        title=f"DTC Non-AC / Cluster Bus (Route {assigned_bus_no})",
                        route_name="DTC NON-AC BUS",
                        category_tag="DTC_NON_AC_BUS",
                        summary_badges=non_ac_badges,
                        legs=[non_ac_leg],
                        fare_estimate=non_ac_est,
                        direct_cab_fare=benchmark_fare,
                        co2_saved_kg=round(bus_km * 0.12, 2),
                    ))

            bus_stops_orig = (
                transit_service.find_nearest_bus_stops(db, req.origin_lat, req.origin_lon, max_radius_km=3.0)
                if db is not None
                else []
            )
            if bus_stops_orig and origin_stations and dest_stations:
                b_orig, _ = bus_stops_orig[0]
                d_stat_bus, _ = dest_stations[0]
                w_b1_m, w_b1_s, w_b1_poly, w_b1_coords = get_leg_route_geometry(
                    req.origin_lat, req.origin_lon, b_orig.latitude, b_orig.longitude, "WALK"
                )
                w_b2_m, w_b2_s, w_b2_poly, w_b2_coords = get_leg_route_geometry(
                    d_stat_bus.latitude, d_stat_bus.longitude, req.dest_lat, req.dest_lon, "WALK"
                )
                bus_no = (
                    b_orig.routes_serviced.split(",")[0].strip()
                    if (b_orig.routes_serviced and b_orig.routes_serviced.strip())
                    else "505"
                )
                for interchange_stat, _ in origin_stations:
                    metro_bus_journey = transit_service.plan_metro_journey(
                        db, interchange_stat, d_stat_bus, has_smart_card=req.has_smart_card
                    )
                    if not metro_bus_journey:
                        continue
                    bus_m, bus_s, bus_poly, bus_coords = get_leg_route_geometry(
                        b_orig.latitude, b_orig.longitude, interchange_stat.latitude, interchange_stat.longitude, "BUS"
                    )
                    bus_km = bus_m / 1000.0
                    eff_bus_s = (
                        max(bus_s, (bus_km / live_corridor_kmh) * 3600.0)
                        if live_corridor_kmh
                        else bus_s
                    )
                    bus_fare, bus_desc = transit_service.calculate_dtc_bus_fare(
                        db, bus_km, is_ac=True, qualifies_pink_pass=req.pink_pass
                    )
                    mb_dist_m = metro_bus_journey["distance_km"] * 1000.0
                    mb_dur_s = metro_bus_journey["duration_min"] * 60.0
                    mb_poly = encode_polyline(metro_bus_journey["path_coords"])

                    t0 = base_departure_dt
                    l1 = self._build_leg(
                        route_id=str(uuid.uuid4())[:8], seq=1, mode=ModeType.WALK, provider="Walking",
                        start_name=req.origin_name, start_lat=req.origin_lat, start_lon=req.origin_lon,
                        end_name=b_orig.name, end_lat=b_orig.latitude, end_lon=b_orig.longitude,
                        fare=0.0, instructions=f"Walk {int(w_b1_m)}m to {b_orig.name}",
                        line_color="#EA580C", start_dt=t0,
                        custom_geom=(w_b1_m, w_b1_s, w_b1_poly, w_b1_coords)
                    )
                    t1 = t0 + timedelta(seconds=w_b1_s)
                    bus_leg_details = {
                        "bus_type": "DTC AC Low-Floor",
                        "bus_route": f"Route {bus_no}",
                        "bus_no": bus_no,
                        "category": f"Bus {bus_no}",
                        "one_delhi_qr_fare": round(bus_fare * 0.9, 1) if bus_fare > 0 else 0.0,
                    }
                    bus_leg_stops = find_route_stops_between(
                        bus_no, b_orig.latitude, b_orig.longitude, interchange_stat.latitude, interchange_stat.longitude
                    )
                    if bus_leg_stops:
                        bus_leg_details.update(bus_leg_stops)
                    if live_bus:
                        bus_leg_details.update({
                            "live_tracking": True,
                            "bus_registration": live_bus["nearest_bus_reg"],
                            "live_eta_min": live_bus["eta_min"],
                        })
                    l2 = self._build_leg(
                        route_id=str(uuid.uuid4())[:8], seq=2, mode=ModeType.BUS, provider="DTC",
                        start_name=b_orig.name, start_lat=b_orig.latitude, start_lon=b_orig.longitude,
                        end_name=f"{interchange_stat.name} Metro Station", end_lat=interchange_stat.latitude, end_lon=interchange_stat.longitude,
                        fare=bus_fare, instructions=f"Board DTC AC Bus (Route {bus_no}) from {b_orig.name} to {interchange_stat.name} Metro Station",
                        line_color="#DC2626", start_dt=t1,
                        vehicle_details=bus_leg_details,
                        custom_geom=(bus_m, eff_bus_s, bus_poly, bus_coords),
                        fare_estimate=FareEstimate(
                            fare_inr=bus_fare, range_min=bus_fare, range_max=bus_fare,
                            confidence="Low", source=FareSource.ESTIMATED_FALLBACK,
                            data_freshness_desc=bus_desc,
                            details={"fare_provenance": "LOCAL_DATABASE_FARE_SLAB"}, is_official_tariff=False,
                        )
                    )
                    t2 = t1 + timedelta(seconds=eff_bus_s)
                    l3 = self._build_leg(
                        route_id=str(uuid.uuid4())[:8], seq=3, mode=ModeType.METRO, provider="DMRC",
                        start_name=f"{interchange_stat.name} Metro Station", start_lat=interchange_stat.latitude, start_lon=interchange_stat.longitude,
                        end_name=f"{d_stat_bus.name} Metro Station", end_lat=d_stat_bus.latitude, end_lon=d_stat_bus.longitude,
                        fare=metro_bus_journey["fare_inr"], instructions=f"Board Metro from {interchange_stat.name} to {d_stat_bus.name}",
                        line_color="#2563EB", start_dt=t2,
                        vehicle_details={
                            "line_name": interchange_stat.line_name,
                            "station_count": metro_bus_journey["station_count"],
                            "interchanges": metro_bus_journey["interchanges"],
                            "line_segments": metro_bus_journey.get("line_segments", []),
                            "interchange_stations": metro_bus_journey.get("interchange_stations", []),
                            "estimated_in_vehicle_duration_seconds": metro_bus_journey["estimated_in_vehicle_duration_min"] * 60.0,
                            "estimated_internal_interchange_duration_seconds": metro_bus_journey["estimated_internal_interchange_duration_min"] * 60.0,
                            "duration_status": metro_bus_journey["duration_status"],
                        },
                        custom_geom=(mb_dist_m, mb_dur_s, mb_poly, metro_bus_journey["path_coords"]),
                        fare_estimate=self._build_metro_fare_estimate(metro_bus_journey)
                    )
                    t3 = t2 + timedelta(seconds=mb_dur_s)
                    l4 = self._build_leg(
                        route_id=str(uuid.uuid4())[:8], seq=4, mode=ModeType.WALK, provider="Walking",
                        start_name=f"{d_stat_bus.name} Metro Station", start_lat=d_stat_bus.latitude, start_lon=d_stat_bus.longitude,
                        end_name=req.dest_name, end_lat=req.dest_lat, end_lon=req.dest_lon,
                        fare=0.0, instructions=f"Walk {int(w_b2_m)}m to {req.dest_name}",
                        line_color="#EA580C", start_dt=t3,
                        custom_geom=(w_b2_m, w_b2_s, w_b2_poly, w_b2_coords)
                    )

                    candidate = self._assemble_route(
                        route_id=str(uuid.uuid4())[:8],
                        title="Walk + DTC Bus + Metro + Walk",
                        route_name="WALK + BUS + METRO + WALK",
                        category_tag="DTC_BUS",
                        summary_badges=["Bus + Metro Integration", f"Fare: ₹{int(bus_fare + metro_bus_journey['fare_inr'])}"],
                        legs=[l1, l2, l3, l4],
                        fare_estimate=None,
                        direct_cab_fare=benchmark_fare,
                        co2_saved_kg=round(cab_dist_km * 0.15, 2)
                    )
                    if self._route_is_connected(candidate, req.origin_lat, req.origin_lon, req.dest_lat, req.dest_lon) and self._route_geometry_is_valid(candidate):
                        generated_routes.append(candidate)
                        break

        # Reject disconnected candidates before preference filtering. This preserves
        # valid alternatives and never rewrites their original leg coordinates.
        connected_routes = []
        invalid_route_count = 0
        for route in generated_routes:
            locations_connected = self._route_is_connected(
                route, req.origin_lat, req.origin_lon, req.dest_lat, req.dest_lon
            )
            geometry_valid = self._route_geometry_is_valid(route)
            if locations_connected and geometry_valid:
                connected_routes.append(route)
            else:
                invalid_route_count += 1
                # Report categories and numeric endpoint deviations only; never
                # log provider URLs or raw user locations.
                for previous, current in zip(route.legs, route.legs[1:]):
                    try:
                        declared_gap = haversine_distance_m(
                            previous.end_location.latitude, previous.end_location.longitude,
                            current.start_location.latitude, current.start_location.longitude,
                        )
                        geometry_gap = haversine_distance_m(
                            *previous.decoded_coordinates[-1], *current.decoded_coordinates[0]
                        )
                        logger.info(
                            "Route junction rejection details: route=%s modes=%s/%s declared_gap_m=%.1f geometry_gap_m=%.1f",
                            route.route_name, previous.mode.value, current.mode.value,
                            declared_gap, geometry_gap,
                        )
                    except (TypeError, ValueError, IndexError):
                        logger.info("Route junction rejection details: route=%s reason=malformed_geometry", route.route_name)
                for leg in route.legs:
                    coords = leg.decoded_coordinates
                    if not coords or len(coords) < 2:
                        logger.info("Route candidate rejection: mode=%s reason=missing_geometry", leg.mode.value)
                        continue
                    try:
                        start_gap = haversine_distance_m(leg.start_location.latitude, leg.start_location.longitude, *coords[0])
                        end_gap = haversine_distance_m(leg.end_location.latitude, leg.end_location.longitude, *coords[-1])
                        logger.info(
                            "Route candidate rejection: route=%s mode=%s source=%s locations_connected=%s geometry_valid=%s endpoint_gaps_m=%.1f,%.1f",
                            route.route_name, leg.mode.value, leg.geometry_source,
                            locations_connected, geometry_valid, start_gap, end_gap,
                        )
                    except (TypeError, ValueError, IndexError):
                        logger.info("Route candidate rejection: mode=%s reason=malformed_geometry", leg.mode.value)
        generated_routes = connected_routes

        # -------------------------------------------------------------
        # 4. Mandatory Constraint Filtering
        # -------------------------------------------------------------
        valid_routes = []
        for r in generated_routes:
            # Check maximum walking distance: limit individual walk legs to max_walking + 400m,
            # and total trip walking across multiple legs to max_walking * 1.6 + 200m
            # (Direct Walk for short trips <= 3.5 km is preserved so users always see a ₹0 walk option)
            walk_legs = [l for l in r.legs if l.mode == ModeType.WALK]
            if r.route_name != "WALK":
                if any(l.distance_meters > (req.max_walking_meters + 500) for l in walk_legs):
                    continue
                max_allowed_walk = (req.max_walking_meters * 1.6 + 200) if len(walk_legs) >= 2 else (req.max_walking_meters + 200)
                if r.walking_distance_meters > max_allowed_walk:
                    continue
            # Check maximum trip budget
            if req.max_budget_inr and r.total_estimated_fare > req.max_budget_inr:
                continue
            # Check wheelchair accessibility
            if req.wheelchair_accessible:
                has_inaccessible = any(l.mode == ModeType.BIKE for l in r.legs)
                if has_inaccessible:
                    continue
            valid_routes.append(r)

        # Ensure Walk + Metro and Walk + DTC Bus suggestions are always represented if generated
        # (unless excluded by explicit budget), even when max_walking_meters is tight
        for required_name in ("WALK + METRO + WALK", "WALK + DTC BUS + WALK"):
            if not any(r.route_name == required_name for r in valid_routes):
                fallback_candidates = [
                    r for r in generated_routes
                    if r.route_name == required_name
                    and (not req.max_budget_inr or r.total_estimated_fare <= req.max_budget_inr)
                ]
                if fallback_candidates:
                    valid_routes.append(min(fallback_candidates, key=lambda r: r.walking_distance_meters))

        logger.info(
            "Route candidate diagnostics: generated=%d invalid_or_disconnected=%d valid=%d metro=%s",
            len(generated_routes),
            invalid_route_count,
            len(valid_routes),
            metro_diagnostics,
        )

        if not valid_routes:
            # Do not return routes that violate an explicit budget constraint.
            # With no budget constraint, preserve the existing best-effort behavior.
            valid_routes = [] if req.max_budget_inr else generated_routes

        # -------------------------------------------------------------
        # 5. Multi-Criteria Scoring & Personalized Ranking
        # -------------------------------------------------------------
        ranked_routes = self._score_routes(valid_routes, req.priority)

        # Assign Category Badges
        if ranked_routes:
            fastest_idx = min(range(len(ranked_routes)), key=lambda i: ranked_routes[i].total_journey_duration_min)
            cheapest_idx = min(range(len(ranked_routes)), key=lambda i: ranked_routes[i].total_estimated_fare)
            least_walk_idx = min(range(len(ranked_routes)), key=lambda i: ranked_routes[i].walking_distance_meters)
            least_trans_idx = min(range(len(ranked_routes)), key=lambda i: ranked_routes[i].transfer_count)

            ranked_routes[fastest_idx].category_tag = "FASTEST"
            ranked_routes[cheapest_idx].category_tag = "CHEAPEST"
            ranked_routes[least_walk_idx].category_tag = "LEAST_WALKING"
            ranked_routes[least_trans_idx].category_tag = "LEAST_TRANSFERS"
            ranked_routes[0].category_tag = "BEST_OVERALL"
            ranked_routes[0].is_recommended = True

        comp_time = (datetime.now(timezone.utc) - start_time).total_seconds() * 1000.0

        response = SearchResponse(
            query=req,
            direct_cab_benchmark=direct_cab_benchmark,
            routes=ranked_routes,
            total_options_analyzed=len(generated_routes),
            computation_time_ms=round(comp_time, 1)
        )
        while len(self._route_result_cache) >= 128:
            oldest_key = min(
                self._route_result_cache,
                key=lambda key: self._route_result_cache[key][0],
            )
            self._route_result_cache.pop(oldest_key, None)
        self._route_result_cache[cache_key] = (datetime.now(timezone.utc), response)
        return response

    def _score_routes(self, routes: List[RouteOption], priority: RoutePriority) -> List[RouteOption]:
        if not routes:
            return []

        min_cost = min(r.total_estimated_fare for r in routes) or 1.0
        max_cost = max(r.total_estimated_fare for r in routes) or 1.0
        min_time = min(r.total_journey_duration_min for r in routes) or 1.0
        max_time = max(r.total_journey_duration_min for r in routes) or 1.0
        min_walk = min(r.walking_distance_meters for r in routes) or 1.0
        max_walk = max(r.walking_distance_meters for r in routes) or 1.0

        if priority == RoutePriority.FASTEST:
            w_cost, w_time, w_walk, w_trans = 0.15, 0.70, 0.10, 0.05
        elif priority == RoutePriority.CHEAPEST:
            w_cost, w_time, w_walk, w_trans = 0.75, 0.15, 0.05, 0.05
        elif priority == RoutePriority.MOST_COMFORTABLE:
            w_cost, w_time, w_walk, w_trans = 0.10, 0.20, 0.40, 0.30
        elif priority == RoutePriority.LEAST_WALKING:
            w_cost, w_time, w_walk, w_trans = 0.10, 0.15, 0.65, 0.10
        elif priority == RoutePriority.LEAST_TRANSFERS:
            w_cost, w_time, w_walk, w_trans = 0.15, 0.20, 0.15, 0.50
        elif priority == RoutePriority.ECO_FRIENDLY:
            w_cost, w_time, w_walk, w_trans = 0.30, 0.20, 0.10, 0.40
        else:
            w_cost, w_time, w_walk, w_trans = 0.40, 0.35, 0.15, 0.10

        for r in routes:
            norm_cost = (r.total_estimated_fare - min_cost) / (max_cost - min_cost + 1e-5)
            norm_time = (r.total_journey_duration_min - min_time) / (max_time - min_time + 1e-5)
            norm_walk = (r.walking_distance_meters - min_walk) / (max_walk - min_walk + 1e-5)
            norm_trans = min(1.0, r.transfer_count / 3.0)

            score = (w_cost * norm_cost) + (w_time * norm_time) + (w_walk * norm_walk) + (w_trans * norm_trans)
            r.score = round(score * 100.0, 2)

        return sorted(routes, key=lambda x: x.score)

routing_service = RoutingService()
