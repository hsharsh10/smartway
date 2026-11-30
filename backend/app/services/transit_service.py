import math
from itertools import combinations
import networkx as nx
from datetime import datetime, timezone
from types import SimpleNamespace
from typing import List, Dict, Any, Optional, Tuple
from sqlalchemy.orm import Session
from backend.app.models.models import (
    TransitStation, BusStop, TransitFareRule, ProviderVehicleCategory,
    DmrcDatasetImport, DmrcRoute, DmrcStop, DmrcStopTime, DmrcTrip,
)
from backend.app.services.dtc_gtfs import load_dtc_feed
from backend.app.schemas.schemas import FareEstimate, FareSource

def haversine_distance_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Calculates great-circle distance between two coordinates in kilometers."""
    R = 6371.0  # Earth's radius in km
    dlat = math.radians(lat2 - lat1)
    dlon = math.radians(lon2 - lon1)
    a = (math.sin(dlat / 2) ** 2 +
         math.cos(math.radians(lat1)) * math.cos(math.radians(lat2)) *
         math.sin(dlon / 2) ** 2)
    c = 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))
    return round(R * c, 3)

class TransitService:
    def __init__(self):
        self.metro_graph = nx.Graph()
        self.stations: Dict[int, TransitStation] = {}
        self.is_graph_built = False
        self.graph_source = "LEGACY_SEEDED"
        self.gtfs_dataset_id: Optional[int] = None
        self.gtfs_station_nodes = {}
        self._bus_stops_cache: Optional[Tuple[float, List[BusStop]]] = None

    @staticmethod
    def _valid_station_record(station: TransitStation) -> bool:
        """Return whether a station has enough trusted data for graph use."""
        station_id = getattr(station, "id", None)
        station_name = getattr(station, "name", None)
        line_name = getattr(station, "line_name", None)
        lat = getattr(station, "latitude", None)
        lon = getattr(station, "longitude", None)
        sequence = getattr(station, "sequence_order", None)
        return (
            isinstance(station_id, int) and not isinstance(station_id, bool) and station_id > 0
            and isinstance(station_name, str) and bool(station_name.strip())
            and isinstance(line_name, str) and bool(line_name.strip())
            and isinstance(sequence, int) and not isinstance(sequence, bool) and sequence >= 0
            and isinstance(lat, (int, float)) and math.isfinite(float(lat)) and -90.0 <= float(lat) <= 90.0
            and isinstance(lon, (int, float)) and math.isfinite(float(lon)) and -180.0 <= float(lon) <= 180.0
        )

    @staticmethod
    def _declared_interchange_lines(station: TransitStation) -> List[str]:
        raw_lines = getattr(station, "interchange_lines", "") or ""
        if not isinstance(raw_lines, str):
            return []
        return [line.strip() for line in raw_lines.split(",") if line.strip()]

    def build_network_graph(self, db: Session):
        """Build a provisional graph from validated local station metadata."""
        latest_gtfs = None
        try:
            dataset_query = db.query(DmrcDatasetImport)
            if hasattr(dataset_query, "filter_by"):
                imports = dataset_query.filter_by(dataset_key="DMRC").order_by(DmrcDatasetImport.id.desc())
                latest_gtfs = imports.filter_by(status="ACTIVE").first()
                if latest_gtfs is None:
                    latest_gtfs = imports.filter_by(status="IMPORTED").first()
        except (AttributeError, TypeError):
            latest_gtfs = None
        if latest_gtfs:
            self.build_gtfs_network_graph(db, latest_gtfs.id)
            return

        raw_stations = db.query(TransitStation).all()
        valid_stations = [s for s in raw_stations if self._valid_station_record(s)]

        # Duplicate IDs and sequence positions are ambiguous. Exclude the affected
        # records instead of allowing them to create arbitrary graph edges.
        seen_ids = set()
        stations = []
        for station in valid_stations:
            if station.id in seen_ids:
                continue
            seen_ids.add(station.id)
            stations.append(station)

        sequence_counts: Dict[str, Dict[int, int]] = {}
        for station in stations:
            line_counts = sequence_counts.setdefault(station.line_name, {})
            line_counts[station.sequence_order] = line_counts.get(station.sequence_order, 0) + 1
        ambiguous_positions = {
            line_name: {sequence for sequence, count in counts.items() if count > 1}
            for line_name, counts in sequence_counts.items()
        }
        stations = [
            station for station in stations
            if station.sequence_order not in ambiguous_positions.get(station.line_name, set())
        ]

        self.stations = {s.id: s for s in stations}
        self.metro_graph.clear()

        # Add nodes
        for s in stations:
            self.metro_graph.add_node(
                s.id,
                name=s.name,
                line=s.line_name,
                color=s.line_color,
                lat=s.latitude,
                lon=s.longitude,
                interchange=s.is_interchange
            )

        # Connect consecutive stations on the same line
        lines: Dict[str, List[TransitStation]] = {}
        for s in stations:
            lines.setdefault(s.line_name, []).append(s)

        for line_name, line_stations in lines.items():
            sorted_stations = sorted(line_stations, key=lambda x: x.sequence_order)
            for i in range(len(sorted_stations) - 1):
                s1 = sorted_stations[i]
                s2 = sorted_stations[i + 1]
                # A sequence gap may represent a missing station or a branch;
                # never infer an edge across it.
                if s2.sequence_order != s1.sequence_order + 1:
                    continue
                dist = haversine_distance_km(s1.latitude, s1.longitude, s2.latitude, s2.longitude)
                # Average metro speed ~ 33 km/h = 1.8 mins per km + 0.5 min dwell time
                travel_time_min = (dist / 33.0) * 60.0 + 0.5
                self.metro_graph.add_edge(
                    s1.id, s2.id,
                    weight=travel_time_min,
                    distance_km=dist,
                    line=line_name,
                    edge_type="LINE"
                )

        # Interchanges require reciprocal, line-specific local metadata and an
        # exact shared coordinate. Proximity and similar names are insufficient.
        stations_by_line: Dict[str, List[TransitStation]] = {}
        for station in stations:
            stations_by_line.setdefault(station.line_name, []).append(station)

        for station in stations:
            if not bool(getattr(station, "is_interchange", False)):
                continue
            for target_line in self._declared_interchange_lines(station):
                targets = [
                    candidate for candidate in stations_by_line.get(target_line, [])
                    if candidate.id != station.id
                    and bool(getattr(candidate, "is_interchange", False))
                    and station.line_name in self._declared_interchange_lines(candidate)
                    and candidate.latitude == station.latitude
                    and candidate.longitude == station.longitude
                ]
                if len(targets) != 1:
                    continue
                target = targets[0]
                self.metro_graph.add_edge(
                    station.id, target.id,
                    weight=4.0,
                    distance_km=0.0,
                    line="INTERCHANGE",
                    edge_type="TRANSFER",
                    topology_source="LOCAL_RECIPROCAL_METADATA",
                )

        self.is_graph_built = True
        self.graph_source = "LEGACY_SEEDED"

    def build_gtfs_network_graph(self, db: Session, dataset_id: int) -> None:
        """Build a deduplicated graph from validated GTFS trip stop sequences."""
        routes = {}
        for route in db.query(DmrcRoute).filter_by(dataset_id=dataset_id).all():
            # DMRC names each direction/branch separately, with a shared line prefix.
            prefix, separator, _ = (route.long_name or "").partition("_")
            routes[route.route_id] = prefix if separator else (
                route.short_name or route.long_name or route.route_id
            )
        stops = {
            stop.id: stop
            for stop in db.query(DmrcStop).filter_by(dataset_id=dataset_id).all()
        }
        stop_ids = {stop.stop_id: stop.id for stop in stops.values()}
        patterns = set()
        stop_routes: Dict[int, set] = {}
        current_trip = None
        current_route = None
        current_sequence: List[int] = []

        trip_routes = dict(
            db.query(DmrcTrip.trip_id, DmrcTrip.route_id).filter_by(dataset_id=dataset_id).all()
        )
        query = (
            db.query(DmrcStopTime.trip_id, DmrcStopTime.stop_id)
            .filter_by(dataset_id=dataset_id)
            .order_by(DmrcStopTime.trip_id, DmrcStopTime.stop_sequence)
            .yield_per(500)
        )

        def finish_trip() -> None:
            if current_route is not None and len(current_sequence) >= 2:
                patterns.add((current_route, tuple(current_sequence)))

        for trip_id, gtfs_stop_id in query:
            if trip_id != current_trip:
                finish_trip()
                current_trip = trip_id
                route_id = trip_routes.get(trip_id)
                current_route = routes.get(route_id, route_id)
                current_sequence = []
            stop_id = stop_ids.get(gtfs_stop_id)
            if stop_id is not None and current_route is not None:
                current_sequence.append(stop_id)
                stop_routes.setdefault(stop_id, set()).add(current_route)
        finish_trip()

        self.metro_graph.clear()
        self.stations = {}
        self.gtfs_station_nodes = {}
        for stop_id, stop in stops.items():
            line_names = sorted(stop_routes.get(stop_id, set()))
            line_name = ", ".join(line_names) if line_names else "DMRC GTFS"
            self.stations[stop_id] = SimpleNamespace(
                id=stop_id, name=stop.name, line_name=line_name, line_color="#2563EB",
                latitude=stop.latitude, longitude=stop.longitude,
                sequence_order=0, is_interchange=len(line_names) > 1,
                interchange_lines="",
            )
            self.gtfs_station_nodes[stop_id] = [(stop_id, line) for line in line_names]
            self.metro_graph.add_nodes_from(self.gtfs_station_nodes[stop_id])
            for first, second in combinations(self.gtfs_station_nodes[stop_id], 2):
                self.metro_graph.add_edge(
                    first, second, weight=4.0, distance_km=0.0,
                    line="INTERCHANGE", edge_type="TRANSFER",
                )

        for line_name, sequence in patterns:
            for first, second in zip(sequence, sequence[1:]):
                if first == second:
                    continue
                distance = haversine_distance_km(
                    self.stations[first].latitude, self.stations[first].longitude,
                    self.stations[second].latitude, self.stations[second].longitude,
                )
                self.metro_graph.add_edge(
                    (first, line_name), (second, line_name),
                    weight=(distance / 33.0) * 60.0 + 0.5,
                    distance_km=distance, line=line_name, edge_type="LINE",
                    topology_source="DMRC_GTFS_TRIP_STOP_SEQUENCE",
                )
        self.gtfs_dataset_id = dataset_id
        self.graph_source = "DMRC_GTFS"
        self.is_graph_built = True

    def find_nearest_stations(
        self, db: Session, lat: float, lon: float, max_radius_km: float = 6.0, limit: int = 4
    ) -> List[Tuple[TransitStation, float]]:
        """Finds closest metro stations within radius in km."""
        if db is not None and not self.is_graph_built:
            self.build_network_graph(db)
        if self.graph_source == "DMRC_GTFS":
            stations = list(self.stations.values())
        else:
            stations = db.query(TransitStation).all()
        results = []
        seen_ids = set()
        for s in stations:
            if not self._valid_station_record(s) or s.id in seen_ids:
                continue
            if self.graph_source == "DMRC_GTFS":
                if not self.gtfs_station_nodes.get(s.id):
                    continue
            elif self.is_graph_built and s.id not in self.metro_graph:
                continue
            seen_ids.add(s.id)
            d = haversine_distance_km(lat, lon, s.latitude, s.longitude)
            if d <= max_radius_km:
                results.append((s, d))
        results.sort(key=lambda x: (x[1], x[0].line_name, x[0].sequence_order, x[0].id))
        return results[:limit]

    def find_nearest_bus_stops(
        self, db: Session, lat: float, lon: float, max_radius_km: float = 2.5, limit: int = 2
    ) -> List[Tuple[BusStop, float]]:
        now = datetime.now(timezone.utc).timestamp()
        if self._bus_stops_cache and now < self._bus_stops_cache[0]:
            stops = self._bus_stops_cache[1]
        else:
            stops = db.query(BusStop).all()
            self._bus_stops_cache = (now + 300.0, stops)
        results = []
        for b in stops:
            d = haversine_distance_km(lat, lon, b.latitude, b.longitude)
            if d <= max_radius_km:
                results.append((b, d))
        results.sort(key=lambda x: x[1])
        return results[:limit]

    def find_best_bus_interchange(
        self, db: Session, origin_lat: float, origin_lon: float, dest_lat: float, dest_lon: float
    ) -> Optional[Tuple[BusStop, float, float]]:
        """Identifies the optimal DTC Bus Interchange Terminal between origin and destination."""
        if db is None:
            return None
        stops = db.query(BusStop).all()
        if not stops:
            return None

        direct_dist = haversine_distance_km(origin_lat, origin_lon, dest_lat, dest_lon)
        candidates = []

        for b in stops:
            d_orig = haversine_distance_km(origin_lat, origin_lon, b.latitude, b.longitude)
            d_dest = haversine_distance_km(b.latitude, b.longitude, dest_lat, dest_lon)
            if d_orig < 0.8 or d_dest < 0.8:
                continue
            total_dist = d_orig + d_dest
            detour_ratio = total_dist / max(1.0, direct_dist)
            terminal_weight = 0.85 if b.is_terminal else 1.0
            score = total_dist * detour_ratio * terminal_weight
            if detour_ratio <= 1.85:
                candidates.append((b, d_orig, d_dest, score))

        if not candidates:
            fallback = []
            for b in stops:
                d_orig = haversine_distance_km(origin_lat, origin_lon, b.latitude, b.longitude)
                d_dest = haversine_distance_km(b.latitude, b.longitude, dest_lat, dest_lon)
                fallback.append((b, d_orig, d_dest, (d_orig + d_dest)))
            fallback.sort(key=lambda x: x[3])
            return (fallback[0][0], fallback[0][1], fallback[0][2]) if fallback else None

        candidates.sort(key=lambda x: x[3])
        best = candidates[0]
        return best[0], best[1], best[2]

    def find_direct_bus_journey(
        self, db: Session, origin_lat: float, origin_lon: float,
        dest_lat: float, dest_lon: float, max_radius_km: float = 3.0
    ) -> Optional[Dict[str, Any]]:
        """Match both stops in boarding order on one local GTFS trip pattern."""
        feed = load_dtc_feed()
        if feed is None:
            return None

        def nearby(lat, lon):
            candidates = {}
            for stop_id, stop in feed.stops.items():
                distance = haversine_distance_km(lat, lon, stop.latitude, stop.longitude)
                if distance <= max_radius_km:
                    candidates[stop_id] = distance
            return candidates

        origins = nearby(origin_lat, origin_lon)
        destinations = nearby(dest_lat, dest_lon)
        if not origins or not destinations:
            return None

        best_rank = None
        best_stops = None
        routes = set()
        for route_number, stops in feed.patterns:
            boarding_positions = {}
            for index, stop_id in enumerate(stops):
                if stop_id in destinations and boarding_positions:
                    boarding = min(
                        (candidate for candidate_id, candidate in boarding_positions.items()
                         if candidate_id != stop_id),
                        default=None,
                    )
                    if boarding is not None:
                        origin_distance, reverse_index = boarding
                        section = stops[-reverse_index:index + 1]
                        rank = (origin_distance + destinations[stop_id], len(section), section)
                        if best_rank is None or rank < best_rank:
                            best_rank, best_stops = rank, section
                            routes = {route_number}
                        elif rank == best_rank:
                            routes.add(route_number)
                if stop_id in origins:
                    boarding_positions[stop_id] = (origins[stop_id], -index)

        if best_stops is None:
            return None
        return {
            "origin_stop": feed.stops[best_stops[0]],
            "destination_stop": feed.stops[best_stops[-1]],
            "route_numbers": sorted(routes),
            "origin_distance_km": origins[best_stops[0]],
            "destination_distance_km": destinations[best_stops[-1]],
            "intermediate_stops": [feed.stops[stop_id].name for stop_id in best_stops[1:-1]],
        }

    def calculate_dmrc_fare(
        self, db: Session, distance_km: float, has_smart_card: bool = True, is_off_peak: bool = False
    ) -> Tuple[float, str]:
        """Return the existing DMRC fare amount without asserting tariff provenance."""
        rules = db.query(TransitFareRule).filter(TransitFareRule.system == "DMRC").all()
        applicable = None
        for r in rules:
            if r.min_distance_km <= distance_km < r.max_distance_km:
                applicable = r
                break
        if not applicable and rules:
            applicable = sorted(rules, key=lambda x: x.max_distance_km)[-1]

        if not applicable:
            return 32.0, "DMRC Standard Flat"
        if has_smart_card:
            if is_off_peak:
                return round(applicable.off_peak_fare, 1), "DMRC Smart Card (20% Off-Peak)"
            return round(applicable.smart_card_fare, 1), "DMRC Smart Card (10% Discount)"
        return round(applicable.standard_fare, 1), "DMRC Standard Token"

    def calculate_dmrc_fare_with_provenance(
        self, db: Session, distance_km: float, has_smart_card: bool = True, is_off_peak: bool = False
    ) -> Tuple[float, str, Dict[str, Any]]:
        """Calculate the existing DMRC fare and expose its evidence class."""
        fare, description = self.calculate_dmrc_fare(
            db, distance_km, has_smart_card=has_smart_card, is_off_peak=is_off_peak
        )
        try:
            rules = db.query(TransitFareRule).filter(TransitFareRule.system == "DMRC").all()
        except (AttributeError, TypeError):
            rules = []

        if not rules:
            return fare, description, {
                "fare_provenance": "HARDCODED_FALLBACK_ESTIMATE",
                "fare_data_status": "Hardcoded fallback estimate; tariff source and effective date unavailable",
                "is_official_tariff": False,
            }
        return fare, description, {
            "fare_provenance": "DATABASE_CONFIGURED_ESTIMATE",
            "fare_data_status": "Database-configured fare estimate; authoritative tariff source and effective date unavailable",
            "is_official_tariff": False,
        }

    def plan_metro_journey(
        self, db: Session, start_station: TransitStation, end_station: TransitStation,
        has_smart_card: bool = True, is_off_peak: bool = False
    ) -> Optional[Dict[str, Any]]:
        if not self.is_graph_built:
            self.build_network_graph(db)

        if not self._valid_station_record(start_station) or not self._valid_station_record(end_station):
            return None
        if start_station.id == end_station.id:
            return None
        imported = self.graph_source == "DMRC_GTFS"
        try:
            if imported:
                starts = self.gtfs_station_nodes.get(start_station.id)
                ends = self.gtfs_station_nodes.get(end_station.id, [])
                if not starts or not ends:
                    return None
                distances, paths = nx.multi_source_dijkstra(self.metro_graph, starts)
                target = min(ends, key=lambda node: distances.get(node, math.inf))
                if target not in paths:
                    return None
                path_nodes = paths[target]
                path_ids = [path_nodes[0][0]]
                for stop_id, _ in path_nodes[1:]:
                    if stop_id != path_ids[-1]:
                        path_ids.append(stop_id)
            else:
                path_nodes = path_ids = nx.shortest_path(
                    self.metro_graph, source=start_station.id, target=end_station.id, weight="weight"
                )
            estimated_in_vehicle_duration_min = 0.0
            estimated_internal_interchange_duration_min = 0.0
            total_distance_km = 0.0
            interchange_count = 0
            segments = []
            current_line = None
            current_seg_stations = []

            for u, v in zip(path_nodes, path_nodes[1:]):
                edge_data = self.metro_graph[u][v]
                s_u = self.stations[u[0] if imported else u]
                s_v = self.stations[v[0] if imported else v]

                edge_duration_min = edge_data.get("weight", 2.0)
                if edge_data.get("edge_type") == "TRANSFER":
                    estimated_internal_interchange_duration_min += edge_duration_min
                    interchange_count += 1
                else:
                    estimated_in_vehicle_duration_min += edge_duration_min
                total_distance_km += edge_data.get("distance_km", 1.2)

                line = edge_data.get("line")
                if edge_data.get("edge_type") == "TRANSFER":
                    # Line interchange
                    if current_seg_stations:
                        segments.append({
                            "line": current_line,
                            "stations": current_seg_stations,
                            "from": current_seg_stations[0].name,
                            "to": current_seg_stations[-1].name
                        })
                        current_seg_stations = []
                    current_line = None
                else:
                    if current_line is None:
                        current_line = line
                        current_seg_stations = [s_u, s_v]
                    elif current_line == line:
                        current_seg_stations.append(s_v)
                    else:
                        segments.append({
                            "line": current_line,
                            "stations": current_seg_stations,
                            "from": current_seg_stations[0].name,
                            "to": current_seg_stations[-1].name
                        })
                        current_line = line
                        current_seg_stations = [s_u, s_v]

            if current_seg_stations:
                segments.append({
                    "line": current_line,
                    "stations": current_seg_stations,
                    "from": current_seg_stations[0].name,
                    "to": current_seg_stations[-1].name
                })

            fare_inr, fare_desc, fare_metadata = self.calculate_dmrc_fare_with_provenance(
                db, total_distance_km, has_smart_card=has_smart_card, is_off_peak=is_off_peak
            )

            path_coords = [[self.stations[sid].latitude, self.stations[sid].longitude] for sid in path_ids]

            return {
                "start_station": start_station,
                "end_station": end_station,
                "station_count": len(path_ids),
                "distance_km": round(total_distance_km, 2),
                "duration_min": round(
                    estimated_in_vehicle_duration_min + estimated_internal_interchange_duration_min, 1
                ),
                "estimated_in_vehicle_duration_min": round(estimated_in_vehicle_duration_min, 1),
                "estimated_internal_interchange_duration_min": round(
                    estimated_internal_interchange_duration_min, 1
                ),
                "duration_status": "estimated; excludes schedule-based waiting and live service conditions",
                "fare_inr": fare_inr,
                "fare_desc": fare_desc,
                "fare_provenance": fare_metadata["fare_provenance"],
                "fare_data_status": fare_metadata["fare_data_status"],
                "fare_is_official_tariff": fare_metadata["is_official_tariff"],
                "interchanges": interchange_count,
                "line_segments": [
                    {
                        "line": segment["line"],
                        "from": segment["from"],
                        "to": segment["to"],
                        "end_coordinates": [
                            segment["stations"][-1].latitude, segment["stations"][-1].longitude
                        ],
                        "stations": [station.name for station in segment["stations"]],
                    }
                    for segment in segments
                ],
                "interchange_stations": [
                    segment["to"]
                    for segment in segments[:-1]
                ] if len(segments) > 1 else [],
                "path_coords": path_coords
            }
        except (nx.NetworkXNoPath, nx.NodeNotFound):
            return None

    def calculate_metered_auto_fare(self, distance_km: float, is_night: bool = False, waiting_min: float = 5.0) -> Tuple[float, Dict[str, Any]]:
        """GNCTD official auto meter: ₹30 for first 1.5km + ₹11/km + 25% night surcharge (11PM-5AM)."""
        base_dist = 1.5
        base_fare = 30.0
        extra_km = max(0.0, distance_km - base_dist)
        dist_charge = extra_km * 11.0
        waiting_charge = waiting_min * 0.75
        subtotal = base_fare + dist_charge + waiting_charge
        surcharge = subtotal * 0.25 if is_night else 0.0
        total = round(subtotal + surcharge, 1)

        return total, {
            "base_fare": base_fare,
            "dist_charge": round(dist_charge, 1),
            "waiting_charge": round(waiting_charge, 1),
            "night_surcharge": round(surcharge, 1)
        }

    def calculate_dtc_bus_fare(self, db: Session, distance_km: float, is_ac: bool = True, qualifies_pink_pass: bool = False) -> Tuple[float, str]:
        """Calculates DTC Bus fare with support for Delhi Govt Pink Pass (₹0 for women)."""
        if qualifies_pink_pass:
            return 0.0, "DTC Pink Pass (Free Travel for Women)"

        system_name = "DTC_AC" if is_ac else "DTC_NON_AC"
        rules = db.query(TransitFareRule).filter(TransitFareRule.system == system_name).all()
        for r in rules:
            if r.min_distance_km <= distance_km < r.max_distance_km:
                return r.standard_fare, f"{'AC' if is_ac else 'Non-AC'} Bus Ticket"
        return (25.0 if is_ac else 15.0), f"{'AC' if is_ac else 'Non-AC'} Bus Ticket"

transit_service = TransitService()
