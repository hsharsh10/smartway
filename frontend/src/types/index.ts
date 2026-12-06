export type ModeType = "WALK" | "METRO" | "BUS" | "AUTO" | "CAB" | "BIKE";

export type FareSource = "LIVE_API" | "OBSERVED" | "ML_PREDICTED" | "ESTIMATED_FALLBACK";

export type RoutePriority =
  | "best_overall"
  | "fastest"
  | "cheapest"
  | "comfortable"
  | "least_walking"
  | "least_transfers"
  | "eco_friendly";

export type TravelModeFilter = "all" | "public_only" | "cab_auto_only" | "mixed";

export interface FareEstimate {
  fare_inr: number;
  range_min?: number;
  range_max?: number;
  confidence?: "High" | "Medium" | "Low";
  source: FareSource;
  data_freshness_desc?: string;
  details?: Record<string, any>;
  is_official_tariff?: boolean;
  classification?: string;
  verification_status?: string;
  verification_method?: string;
  quote_captured_at?: string;
  quote_expires_at?: string;
}

export type LocationSource = "GPS" | "PLACES_AUTOCOMPLETE" | "MAP_PIN" | "MANUAL_ADDRESS";

export interface StandardizedLocation {
  place_id?: string;
  name: string;
  formatted_address: string;
  latitude: number;
  longitude: number;
  source: LocationSource;
  accuracy_meters?: number;
}

export interface LocationInfo {
  name: string;
  latitude: number;
  longitude: number;
}

export interface RouteLeg {
  leg_id?: string;
  sequence?: number;
  mode: ModeType;
  provider: string;
  start_location?: LocationInfo;
  end_location?: LocationInfo;
  distance_meters?: number;
  duration_seconds?: number;
  fare?: number;
  start_time?: string;
  end_time?: string;
  encoded_polyline?: string;
  decoded_coordinates?: [number, number][];
  vehicle_or_transit_details?: Record<string, any>;

  // Backward compatibility fields
  vehicle_name?: string;
  from_name?: string;
  to_name?: string;
  distance_km?: number;
  duration_min?: number;
  wait_time_min?: number;
  fare_inr?: number;
  fare_estimate?: FareEstimate;
  instructions?: string;
  line_color?: string;
  path_coords?: [number, number][];
  is_accessible?: boolean;
  geometry_source?: "OLA_MAPS" | "GOOGLE_ROUTES" | "OSRM" | "SYNTHETIC_CORRIDOR" | "TRANSIT_STATION_COORDINATES" | "UNKNOWN";
}

export type RouteSegment = RouteLeg;

export interface RouteOption {
  id: string;
  title: string;
  route_name?: string;
  summary_badges: string[];
  category_tag: string;
  departure_time?: string;
  arrival_time?: string;
  total_estimated_fare?: number;
  total_fare_inr: number;
  fare_estimate: FareEstimate;
  total_journey_duration_min?: number;
  total_duration_min: number;
  total_duration_seconds?: number;
  walking_distance_meters?: number;
  driving_distance_meters?: number;
  metro_distance_meters?: number;
  bus_distance_meters?: number;
  total_distance_meters?: number;
  total_walking_km: number;
  transfer_count: number;
  motorized_legs_count?: number;
  direct_cab_savings_inr: number;
  direct_cab_fare_inr: number;
  co2_saved_kg: number;
  score: number;
  legs?: RouteLeg[];
  segments: RouteLeg[];
  is_recommended?: boolean;
  warning?: string;
}

export interface SearchRequest {
  origin_name: string;
  origin_lat?: number;
  origin_lon?: number;
  dest_name: string;
  dest_lat?: number;
  dest_lon?: number;
  pickup?: StandardizedLocation;
  destination?: StandardizedLocation;
  travel_date?: string;
  travel_time?: string;
  travel_datetime?: string;
  passenger_count: number;
  mode_preference: TravelModeFilter;
  priority: RoutePriority;
  max_walking_meters: number;
  max_budget_inr?: number;
  has_smart_card: boolean;
  pink_pass: boolean;
  wheelchair_accessible: boolean;
}

export interface SearchResponse {
  query: SearchRequest;
  direct_cab_benchmark: RouteOption;
  routes: RouteOption[];
  total_options_analyzed: number;
  computation_time_ms: number;
  disclaimer: string;
}

export interface PopularCorridor {
  id: string;
  title: string;
  origin: { name: string; lat: number; lon: number };
  dest: { name: string; lat: number; lon: number };
  description: string;
}

export interface MLModelMetrics {
  mae: number;
  mdae: number;
  e90: number;
  samples: number;
}

export interface LiveBusVehicle {
  vehicle_id: string;
  route_id: string;
  trip_id: string;
  operator_type?: "DTC" | "DTC_EV" | "CLUSTER";
  latitude: number;
  longitude: number;
  speed_kmh: number;
  timestamp: number;
  age_seconds?: number;
  distance_meters: number;
  eta_minutes: number;
  effective_speed_kmh: number;
  nearest_stop_index?: number;
  nearest_stop_name?: string;
}

export interface BusRouteSummary {
  route_number: string;
  name: string;
  operator: string;
  service_type: string;
  frequency_min: string;
  stop_count: number;
  origin: string;
  destination: string;
  bus_connections?: number;
  metro_connections: number;
  stops_preview: string[];
}

export interface BusRouteStop {
  sequence: number;
  name: string;
  latitude: number;
  longitude: number;
  bus_interchanges?: string[];
  metro_interchange: string | null;
  is_terminal: boolean;
}

export interface BusRouteDetail {
  route_number: string;
  name: string;
  operator: string;
  service_type: string;
  frequency_min: string;
  total_distance_km: number;
  estimated_end_to_end_min: number;
  fares: {
    non_ac_slabs: string;
    ac_slabs: string;
    one_delhi_qr: string;
    pink_pass: string;
  };
  stops: BusRouteStop[];
  polyline_coordinates: [number, number][];
  live_buses: LiveBusVehicle[];
}

export interface MetroLineBadge {
  line_name: string;
  line_code: string;
  display_name: string;
  color: string;
}

export interface MetroWalkwayInterchange extends MetroLineBadge {
  station_name: string;
}

export interface MetroLineSummary {
  line_code: string;
  line_name: string;
  display_name: string;
  corridor_label: string;
  color: string;
  operator: string;
  frequency_min: string;
  station_count: number;
  origin: string;
  destination: string;
  interchange_count: number;
  total_distance_km: number;
  matched_stations?: string[];
  stations_preview: string[];
}

export interface MetroStationStop {
  sequence: number;
  name: string;
  latitude: number;
  longitude: number;
  interchanges: MetroLineBadge[];
  walkway_interchanges?: MetroWalkwayInterchange[];
  nearby_bus_routes?: string[];
  is_terminal: boolean;
}

export interface MetroLineDetail {
  line_code: string;
  line_name: string;
  display_name: string;
  corridor_label: string;
  color: string;
  operator: string;
  frequency_min: string;
  total_distance_km: number;
  estimated_end_to_end_min: number;
  fares: {
    standard_slabs: string;
    smart_card: string;
    off_peak: string;
    pass_note: string;
  };
  stations: MetroStationStop[];
  polyline_coordinates: [number, number][];
}

export interface MetroNetworkLine {
  line_code: string;
  line_name: string;
  display_name: string;
  color: string;
  operator: string;
  station_count: number;
  total_distance_km: number;
  polyline_coordinates: [number, number][];
  stations: {
    name: string;
    latitude: number;
    longitude: number;
    is_interchange: boolean;
    is_terminal: boolean;
  }[];
}

export interface MetroNetworkHub {
  name: string;
  latitude: number;
  longitude: number;
  lines: MetroLineBadge[];
}

export interface MetroNetworkMap {
  total_lines: number;
  total_stations: number;
  lines: MetroNetworkLine[];
  interchange_hubs: MetroNetworkHub[];
}
