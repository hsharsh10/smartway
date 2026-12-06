import json
import math
import os
import urllib.request
from typing import List, Tuple, Dict, Any, Optional
from backend.app.config import settings
from backend.app.services.ola_maps_adapter import OlaMapsError, ola_maps_adapter

OSRM_WALKING_CAPABLE = settings.osrm_walking_capable

# In-memory geometry cache and provider health circuit-breakers
_GEOMETRY_CACHE: Dict[str, Tuple[float, float, str, List[List[float]]]] = {}
_GEOMETRY_SOURCE_CACHE: Dict[str, str] = {}
_OSRM_FAIL_COUNT = 0
_GOOGLE_ROUTES_UNAVAILABLE = False
GEOMETRY_ENDPOINT_TOLERANCE_M = 130.0


def validate_geometry(
    geometry: Any,
    origin_lat: float,
    origin_lon: float,
    dest_lat: float,
    dest_lon: float,
    tolerance_m: float = GEOMETRY_ENDPOINT_TOLERANCE_M,
) -> bool:
    """Validate a (distance, duration, encoded, [[lat, lon], ...]) result."""
    try:
        distance_m, duration_s, encoded, coordinates = geometry
        if not isinstance(encoded, str) or not encoded:
            return False
        if not isinstance(coordinates, list) or len(coordinates) < 2:
            return False
        if not all(
            isinstance(point, (list, tuple)) and len(point) == 2 and
            isinstance(point[0], (int, float)) and isinstance(point[1], (int, float)) and
            math.isfinite(point[0]) and math.isfinite(point[1]) and
            -90.0 <= point[0] <= 90.0 and -180.0 <= point[1] <= 180.0
            for point in coordinates
        ):
            return False
        if not isinstance(distance_m, (int, float)) or not math.isfinite(distance_m) or distance_m <= 0:
            return False
        if not isinstance(duration_s, (int, float)) or not math.isfinite(duration_s) or duration_s <= 0:
            return False
        return (
            haversine_distance_m(origin_lat, origin_lon, coordinates[0][0], coordinates[0][1]) <= tolerance_m and
            haversine_distance_m(dest_lat, dest_lon, coordinates[-1][0], coordinates[-1][1]) <= tolerance_m
        )
    except (TypeError, ValueError, OverflowError):
        return False

def decode_polyline(polyline_str: str) -> List[List[float]]:
    """Decodes a Google-encoded polyline string into a list of [lat, lon] coordinates."""
    if not polyline_str:
        return []
    index, lat, lng = 0, 0, 0
    coordinates = []
    length = len(polyline_str)
    while index < length:
        b, shift, result = 0, 0, 0
        while True:
            if index >= length:
                break
            b = ord(polyline_str[index]) - 63
            index += 1
            result |= (b & 0x1F) << shift
            shift += 5
            if b < 0x20:
                break
        dlat = ~(result >> 1) if (result & 1) else (result >> 1)
        lat += dlat

        shift, result = 0, 0
        while True:
            if index >= length:
                break
            b = ord(polyline_str[index]) - 63
            index += 1
            result |= (b & 0x1F) << shift
            shift += 5
            if b < 0x20:
                break
        dlng = ~(result >> 1) if (result & 1) else (result >> 1)
        lng += dlng

        coordinates.append([round(lat / 1e5, 6), round(lng / 1e5, 6)])
    return coordinates

def encode_polyline(points: List[List[float]]) -> str:
    """Encodes a list of [lat, lon] coordinates into a Google-encoded polyline string."""
    if not points:
        return ""
    result = []
    prev_lat = 0
    prev_lng = 0
    for point in points:
        lat = int(round(point[0] * 1e5))
        lng = int(round(point[1] * 1e5))
        d_lat = lat - prev_lat
        d_lng = lng - prev_lng
        prev_lat = lat
        prev_lng = lng
        for val in [d_lat, d_lng]:
            val = ~(val << 1) if val < 0 else (val << 1)
            while val >= 0x20:
                result.append(chr((0x20 | (val & 0x1F)) + 63))
                val >>= 5
            result.append(chr(val + 63))
    return "".join(result)

def haversine_distance_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Calculates great-circle distance in meters."""
    R = 6371000.0  # Earth's radius in meters
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlambda = math.radians(lon2 - lon1)
    a = (math.sin(dphi / 2.0) ** 2 +
         math.cos(phi1) * math.cos(phi2) * math.sin(dlambda / 2.0) ** 2)
    c = 2.0 * math.atan2(math.sqrt(a), math.sqrt(1.0 - a))
    return R * c

def _call_ola_directions(
    origin_lat: float, origin_lon: float,
    dest_lat: float, dest_lon: float,
    mode: str,
) -> Optional[Tuple[float, float, str, List[List[float]]]]:
    """Call Ola Directions and accept only a complete, endpoint-valid route."""
    ola_mode = {
        "CAB": "driving",
        "AUTO": "auto",
        "BIKE": "bike",
        "WALK": "walking",
        "BUS": "driving",
    }.get(mode)
    if not ola_maps_adapter.is_configured or ola_mode is None:
        return None

    try:
        payload = ola_maps_adapter.directions(
            f"{origin_lat},{origin_lon}",
            f"{dest_lat},{dest_lon}",
            mode=ola_mode,
            overview="full",
            steps=False,
        )
        if not isinstance(payload, dict) or payload.get("status") not in ("OK", "SUCCESS"):
            return None
        routes = payload.get("routes")
        if not isinstance(routes, list) or not routes or not isinstance(routes[0], dict):
            return None
        route = routes[0]
        legs = route.get("legs")
        if not isinstance(legs, list) or not legs or not isinstance(legs[0], dict):
            return None
        leg = legs[0]
        distance_m = float(leg.get("distance"))
        duration_s = float(leg.get("duration"))
        encoded = route.get("overview_polyline")
        if not isinstance(encoded, str) or not encoded:
            return None
        decoded = decode_polyline(encoded)
        candidate = (distance_m, duration_s, encoded, decoded)

        # Ola reports road-snapped leg endpoints separately from the requested
        # coordinates. Validate the polyline against those reported endpoints
        # when present; the requested locations remain unchanged in the route.
        start_location = leg.get("start_location")
        end_location = leg.get("end_location")
        if isinstance(start_location, dict) and isinstance(end_location, dict):
            snapped_start = (start_location.get("lat"), start_location.get("lng"))
            snapped_end = (end_location.get("lat"), end_location.get("lng"))
            if not all(
                isinstance(value, (int, float)) and math.isfinite(value)
                for value in (*snapped_start, *snapped_end)
            ):
                return None
            if not (
                -90.0 <= snapped_start[0] <= 90.0
                and -180.0 <= snapped_start[1] <= 180.0
                and -90.0 <= snapped_end[0] <= 90.0
                and -180.0 <= snapped_end[1] <= 180.0
            ):
                return None
            validation_origin = snapped_start
            validation_destination = snapped_end
        else:
            validation_origin = (origin_lat, origin_lon)
            validation_destination = (dest_lat, dest_lon)

        return candidate if validate_geometry(
            candidate,
            validation_origin[0], validation_origin[1],
            validation_destination[0], validation_destination[1],
        ) else None
    except (OlaMapsError, TypeError, ValueError, OverflowError):
        return None

def _call_google_routes_v2(
    origin_lat: float, origin_lon: float,
    dest_lat: float, dest_lon: float,
    travel_mode: str,
) -> Optional[Tuple[float, float, str, List[List[float]]]]:
    """Call Google Routes API v2 (computeRoutes) when configured."""
    global _GOOGLE_ROUTES_UNAVAILABLE
    google_key = os.getenv("GOOGLE_MAPS_API_KEY", "").strip()
    if _GOOGLE_ROUTES_UNAVAILABLE or not google_key:
        return None

    url = "https://routes.googleapis.com/directions/v2:computeRoutes"
    headers = {
        "Content-Type": "application/json",
        "X-Goog-Api-Key": google_key,
        "X-Goog-FieldMask": "routes.duration,routes.distanceMeters,routes.polyline.encodedPolyline",
    }
    payload = json.dumps({
        "origin": {"location": {"latLng": {"latitude": origin_lat, "longitude": origin_lon}}},
        "destination": {"location": {"latLng": {"latitude": dest_lat, "longitude": dest_lon}}},
        "travelMode": travel_mode,
    }).encode("utf-8")

    req = urllib.request.Request(url, data=payload, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=1.5) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            if data.get("routes"):
                r = data["routes"][0]
                dist_m = float(r.get("distanceMeters", 0))
                dur_raw = r.get("duration", "0s")
                dur_s = float(dur_raw.replace("s", "")) if isinstance(dur_raw, str) else float(dur_raw)
                encoded = r.get("polyline", {}).get("encodedPolyline", "")
                decoded = decode_polyline(encoded)
                candidate = (dist_m, dur_s, encoded, decoded)
                if validate_geometry(candidate, origin_lat, origin_lon, dest_lat, dest_lon):
                    return candidate
    except Exception:
        _GOOGLE_ROUTES_UNAVAILABLE = True
    return None


def _call_osrm_routing(
    origin_lat: float, origin_lon: float,
    dest_lat: float, dest_lon: float,
    profile: str = "driving"
) -> Optional[Tuple[float, float, str, List[List[float]]]]:
    """Calls public OSRM for driving or walking route geometry."""
    global _OSRM_FAIL_COUNT
    if _OSRM_FAIL_COUNT >= 2:
        return None

    base_url = settings.osrm_base_url or "https://router.project-osrm.org"
    url = f"{base_url}/route/v1/{profile}/{origin_lon},{origin_lat};{dest_lon},{dest_lat}?overview=full&geometries=geojson"
    req = urllib.request.Request(url, headers={"User-Agent": "SmartWayRoutingEngine/2.0"})
    try:
        with urllib.request.urlopen(req, timeout=1.0) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            if data.get("code") == "Ok" and data.get("routes"):
                r = data["routes"][0]
                dist_m = float(r.get("distance", 0))
                dur_s = float(r.get("duration", 0))
                geom = r.get("geometry", {}).get("coordinates", [])
                decoded = [[c[1], c[0]] for c in geom]
                encoded = encode_polyline(decoded)
                candidate = (dist_m, dur_s, encoded, decoded)
                if validate_geometry(candidate, origin_lat, origin_lon, dest_lat, dest_lon):
                    return candidate
    except Exception:
        _OSRM_FAIL_COUNT += 1
    return None

def _generate_realistic_corridor(
    origin_lat: float, origin_lon: float,
    dest_lat: float, dest_lon: float,
    mode: str
) -> Tuple[float, float, str, List[List[float]]]:
    """
    Synthesizes a realistic curved multi-point path along the corridor when external APIs are unavailable.
    Never produces a simple 2-point line for road trips.
    """
    straight_dist_m = haversine_distance_m(origin_lat, origin_lon, dest_lat, dest_lon)
    # Ensure minimum distance so walking inside stations/lots is accounted for
    min_dist_m = 180.0 if mode == "WALK" else 800.0
    effective_dist_m = max(straight_dist_m, min_dist_m)

    # Road winding factor
    winding = 1.15 if mode == "WALK" else 1.28
    road_dist_m = round(effective_dist_m * winding, 1)

    # Speed assumptions
    if mode == "WALK":
        speed_mps = 1.25  # ~4.5 km/h
    elif mode == "BIKE":
        speed_mps = 7.0   # ~25 km/h
    elif mode == "AUTO":
        speed_mps = 5.8   # ~21 km/h
    else:  # CAB / DRIVE / BUS
        speed_mps = 6.6   # ~24 km/h

    dur_s = round(road_dist_m / speed_mps, 1)

    # Create 6-12 intermediate curved waypoints following urban corridor perpendicular offsets
    num_pts = max(4, min(14, int(road_dist_m / 400.0)))
    points = []
    points.append([round(origin_lat, 6), round(origin_lon, 6)])

    dx = dest_lat - origin_lat
    dy = dest_lon - origin_lon
    # Normal vector for lateral curve
    norm_len = math.sqrt(dx*dx + dy*dy) or 1.0
    nx = -dy / norm_len
    ny = dx / norm_len

    for i in range(1, num_pts - 1):
        t = i / (num_pts - 1)
        # Sinusoidal lateral displacement simulating arterial road turns
        lateral_offset = math.sin(t * math.pi) * (0.0018 if mode == "WALK" else 0.0045)
        pt_lat = origin_lat + t * dx + nx * lateral_offset
        pt_lon = origin_lon + t * dy + ny * lateral_offset
        points.append([round(pt_lat, 6), round(pt_lon, 6)])

    points.append([round(dest_lat, 6), round(dest_lon, 6)])
    encoded = encode_polyline(points)
    return road_dist_m, dur_s, encoded, points

def get_leg_route_geometry(
    origin_lat: float, origin_lon: float,
    dest_lat: float, dest_lon: float,
        mode: str  # 'WALK', 'CAB', 'AUTO', 'BIKE', 'BUS'
) -> Tuple[float, float, str, List[List[float]]]:
    """
    Returns (distance_meters, duration_seconds, encoded_polyline, decoded_coordinates)
    using the best available provider (Ola Maps -> safe OSRM -> corridor model).
    """
    cache_key = f"{mode}:{round(origin_lat, 5)},{round(origin_lon, 5)}->{round(dest_lat, 5)},{round(dest_lon, 5)}"
    if cache_key in _GEOMETRY_CACHE:
        return _GEOMETRY_CACHE[cache_key]

    straight_dist = haversine_distance_m(origin_lat, origin_lon, dest_lat, dest_lon)

    # If coordinates are identical or practically on top of each other (<15m)
    if straight_dist < 15.0:
        if mode == "WALK":
            # Real-world concourse / gate entry walking distance inside terminal
            dist_m = 180.0
            dur_s = 144.0  # ~2.4 mins
            # Small 3-point loop representing pedestrian station access
            pts = [
                [origin_lat, origin_lon],
                [origin_lat + 0.0006, origin_lon + 0.0006],
                [dest_lat, dest_lon]
            ]
            res = (dist_m, dur_s, encode_polyline(pts), pts)
            if validate_geometry(res, origin_lat, origin_lon, dest_lat, dest_lon):
                _GEOMETRY_CACHE[cache_key] = res
                _GEOMETRY_SOURCE_CACHE[cache_key] = "SYNTHETIC_CORRIDOR"
                return res

    # 1. Try Ola Maps Directions for supported dedicated modes.
    ola_res = _call_ola_directions(origin_lat, origin_lon, dest_lat, dest_lon, mode)
    if ola_res:
        # A provider-valid snapped path may still be too far from the actual
        # requested endpoints for journey assembly. Try a configured OSRM
        # profile before returning that path for downstream rejection.
        if validate_geometry(ola_res, origin_lat, origin_lon, dest_lat, dest_lon):
            _GEOMETRY_CACHE[cache_key] = ola_res
            _GEOMETRY_SOURCE_CACHE[cache_key] = "OLA_MAPS"
            return ola_res
        if mode in {"CAB", "AUTO"} or (mode == "WALK" and OSRM_WALKING_CAPABLE):
            profile = "walking" if mode == "WALK" else "driving"
            osrm_res = _call_osrm_routing(origin_lat, origin_lon, dest_lat, dest_lon, profile)
            if osrm_res and validate_geometry(osrm_res, origin_lat, origin_lon, dest_lat, dest_lon):
                _GEOMETRY_CACHE[cache_key] = osrm_res
                _GEOMETRY_SOURCE_CACHE[cache_key] = "OSRM"
                return osrm_res
        # Do not replace an unsupported physical gap with a synthetic path.
        _GEOMETRY_CACHE[cache_key] = ola_res
        _GEOMETRY_SOURCE_CACHE[cache_key] = "OLA_MAPS"
        return ola_res

    # 2. Try OSRM. A walking profile is usable only when the operator has
    # explicitly declared that this endpoint supports pedestrian routing.
    if mode != "WALK" or OSRM_WALKING_CAPABLE:
        osrm_profile = {
            "WALK": "walking",
            "BIKE": "cycling",
        }.get(mode, "driving")
        o_res = _call_osrm_routing(origin_lat, origin_lon, dest_lat, dest_lon, osrm_profile)
        if o_res:
            _GEOMETRY_CACHE[cache_key] = o_res
            _GEOMETRY_SOURCE_CACHE[cache_key] = "OSRM"
            return o_res

    # 3. Try Google Routes API v2 if configured as an external provider fallback.
    google_mode = "WALK" if mode == "WALK" else ("BICYCLE" if mode == "BIKE" else "DRIVE")
    g_res = _call_google_routes_v2(origin_lat, origin_lon, dest_lat, dest_lon, google_mode)
    if g_res:
        _GEOMETRY_CACHE[cache_key] = g_res
        _GEOMETRY_SOURCE_CACHE[cache_key] = "GOOGLE_ROUTES"
        return g_res

    # 4. Fallback: High-fidelity corridor synthesis
    c_res = _generate_realistic_corridor(origin_lat, origin_lon, dest_lat, dest_lon, mode)
    if validate_geometry(c_res, origin_lat, origin_lon, dest_lat, dest_lon):
        _GEOMETRY_CACHE[cache_key] = c_res
        _GEOMETRY_SOURCE_CACHE[cache_key] = "SYNTHETIC_CORRIDOR"
        return c_res
    _GEOMETRY_SOURCE_CACHE[cache_key] = "UNKNOWN"
    return (0.0, 0.0, "", [])


def get_geometry_source(origin_lat: float, origin_lon: float,
                        dest_lat: float, dest_lon: float, mode: str,
                        resolve_if_missing: bool = True) -> str:
    """Return the source recorded for this geometry request, without inference."""
    cache_key = f"{mode}:{round(origin_lat, 5)},{round(origin_lon, 5)}->{round(dest_lat, 5)},{round(dest_lon, 5)}"
    if resolve_if_missing and cache_key not in _GEOMETRY_SOURCE_CACHE:
        get_leg_route_geometry(origin_lat, origin_lon, dest_lat, dest_lon, mode)
    return _GEOMETRY_SOURCE_CACHE.get(cache_key, "UNKNOWN")


def get_bus_corridor_polyline(stops: List[Dict[str, Any]]) -> Tuple[float, float, List[List[float]]]:
    """
    Build a continuous road-following polyline through all ordered bus stops.
    Uses a single multi-waypoint OSRM route request first so the bus corridor does
    not make unnecessary turnaround loops at intermediate dual-carriageway stops,
    falling back to per-hop routing if OSRM is unavailable.
    """
    if len(stops) < 2:
        return (0.0, 0.0, [[s["latitude"], s["longitude"]] for s in stops])

    global _OSRM_FAIL_COUNT
    if _OSRM_FAIL_COUNT < 2 and len(stops) <= 25:
        coords_param = ";".join(f"{s['longitude']},{s['latitude']}" for s in stops)
        base_url = settings.osrm_base_url or "https://router.project-osrm.org"
        url = f"{base_url}/route/v1/driving/{coords_param}?overview=full&geometries=geojson"
        req = urllib.request.Request(url, headers={"User-Agent": "SmartWayRoutingEngine/2.0"})
        try:
            with urllib.request.urlopen(req, timeout=2.5) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                if data.get("code") == "Ok" and data.get("routes"):
                    r = data["routes"][0]
                    dist_m = float(r.get("distance", 0))
                    dur_s = float(r.get("duration", 0))
                    geom = r.get("geometry", {}).get("coordinates", [])
                    decoded = [[round(c[1], 6), round(c[0], 6)] for c in geom]
                    if len(decoded) >= 2 and dist_m > 0 and dur_s > 0:
                        return (dist_m, dur_s, decoded)
        except Exception:
            _OSRM_FAIL_COUNT += 1

    polyline_coords: List[List[float]] = []
    total_dist_m = 0.0
    total_dur_s = 0.0
    for a, b in zip(stops, stops[1:]):
        dist_m, dur_s, _, coords = get_leg_route_geometry(
            a["latitude"], a["longitude"], b["latitude"], b["longitude"], "BUS"
        )
        total_dist_m += dist_m
        total_dur_s += dur_s
        if coords:
            if polyline_coords and coords[0] == polyline_coords[-1]:
                polyline_coords.extend(coords[1:])
            else:
                polyline_coords.extend(coords)

    if not polyline_coords:
        polyline_coords = [[s["latitude"], s["longitude"]] for s in stops]
    return (total_dist_m, total_dur_s, polyline_coords)
