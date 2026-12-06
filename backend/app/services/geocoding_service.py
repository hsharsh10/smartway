import json
import logging
import math
import urllib.request
import urllib.parse
from typing import List, Optional, Tuple, Dict, Any
from sqlalchemy.orm import Session

from backend.app.schemas.schemas import StandardizedLocation, LocationSource
from backend.app.models.models import TransitStation, BusStop
from backend.app.services.ola_maps_adapter import OlaMapsAuthenticationError, OlaMapsError, ola_maps_adapter

logger = logging.getLogger("smartway.geocoding")

# In-memory LRU cache for geocoding
_GEOCODE_CACHE: Dict[str, Dict[str, Any]] = {}
_AUTOCOMPLETE_CACHE: Dict[str, List[Dict[str, Any]]] = {}

# High-precision verified local hubs for exact address resolution
VERIFIED_LOCAL_HUBS = [
    {
        "name": "Community Center, Sector 3 Rohini",
        "formatted_address": "Community Center, Plot No. 2 & 3, Sector 3, Rohini, Delhi, 110085, India",
        "latitude": 28.70346,
        "longitude": 77.10648,
        "radius_meters": 450,
        "keywords": ["community", "plot 2", "plot 3", "sector 3", "sector-3", "rohini 3", "sector 3 rohini", "110085"]
    },
    {
        "name": "Rohini Sector 7",
        "formatted_address": "Rohini Sector 7, Near Rohini West Metro Station, Delhi 110085, India",
        "latitude": 28.7041,
        "longitude": 77.1025,
        "radius_meters": 350,
        "keywords": ["sector 7", "sector-7", "rohini 7", "rohini west"]
    },
    {
        "name": "Connaught Place (Rajiv Chowk)",
        "formatted_address": "Connaught Place, New Delhi, Delhi 110001, India",
        "latitude": 28.6328,
        "longitude": 77.2197,
        "radius_meters": 500,
        "keywords": ["connaught", "cp", "rajiv chowk"]
    },
    {
        "name": "DLF Cyber City, Gurugram",
        "formatted_address": "DLF Cyber City, DLF Phase 2, Sector 24, Gurugram, Haryana 122002, India",
        "latitude": 28.4952,
        "longitude": 77.0894,
        "radius_meters": 600,
        "keywords": ["cyber city", "cyber hub", "dlf phase 2"]
    }
]


def _valid_coordinates(latitude: Any, longitude: Any) -> bool:
    try:
        return (
            isinstance(latitude, (int, float))
            and isinstance(longitude, (int, float))
            and not isinstance(latitude, bool)
            and not isinstance(longitude, bool)
            and math.isfinite(float(latitude))
            and math.isfinite(float(longitude))
            and -90.0 <= float(latitude) <= 90.0
            and -180.0 <= float(longitude) <= 180.0
        )
    except (TypeError, ValueError, OverflowError):
        return False


def _coordinate_pair(value: Any) -> Optional[Tuple[float, float]]:
    if not isinstance(value, dict):
        return None
    candidates = [value]
    for key in ("geometry", "location", "position"):
        nested = value.get(key)
        if isinstance(nested, dict):
            candidates.append(nested)
            if isinstance(nested.get("location"), dict):
                candidates.append(nested["location"])
    for candidate in candidates:
        latitude = candidate.get("lat", candidate.get("latitude"))
        longitude = candidate.get("lng", candidate.get("lon", candidate.get("longitude")))
        if _valid_coordinates(latitude, longitude):
            return float(latitude), float(longitude)
    return None


def _provider_records(payload: Any, keys: Tuple[str, ...]) -> List[Dict[str, Any]]:
    if isinstance(payload, list):
        return [item for item in payload if isinstance(item, dict)]
    if not isinstance(payload, dict):
        return []
    for key in keys:
        value = payload.get(key)
        if isinstance(value, list):
            return [item for item in value if isinstance(item, dict)]
        if isinstance(value, dict):
            return [value]
    return [payload]


def _provider_text(record: Dict[str, Any]) -> str:
    for key in ("description", "formatted_address", "address", "name", "display_name"):
        value = record.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    structured = record.get("structured_formatting")
    if isinstance(structured, dict):
        value = structured.get("main_text")
        if isinstance(value, str) and value.strip():
            return value.strip()
    return ""

class GeocodingService:
    def __init__(self):
        self.user_agent = "SmartWayMobilityOptimizer/2.0 (contact: admin@smartway.in)"

    def validate_coordinates(self, lat: float, lon: float) -> bool:
        """Validates that latitude and longitude fall within physical bounds."""
        try:
            return -90.0 <= float(lat) <= 90.0 and -180.0 <= float(lon) <= 180.0
        except (ValueError, TypeError):
            return False

    def reverse_geocode(
        self,
        lat: float,
        lon: float,
        db: Optional[Session] = None,
        source: LocationSource = LocationSource.GPS
    ) -> StandardizedLocation:
        """
        Reverse geocodes arbitrary (lat, lon) coordinates into a human-readable address.
        Strategy: Ola Maps, then valid non-Google fallbacks.
        """
        if not self.validate_coordinates(lat, lon):
            raise ValueError("Coordinates must be finite and within geographic bounds")

        cache_key = f"{round(lat, 5)},{round(lon, 5)}"
        if cache_key in _GEOCODE_CACHE:
            cached = _GEOCODE_CACHE[cache_key]
            return StandardizedLocation(**{**cached, "source": source, "latitude": lat, "longitude": lon})

        # Ola Maps is primary when configured. Provider coordinates are not
        # used to replace the user-selected reverse-geocode coordinates.
        if ola_maps_adapter.is_configured:
            try:
                payload = ola_maps_adapter.reverse_geocode(f"{lat},{lon}")
                records = _provider_records(payload, ("results", "data"))
                if records:
                    record = records[0]
                    address = _provider_text(record)
                    if address:
                        loc_obj = {
                            "place_id": record.get("place_id"),
                            "name": address.split(",")[0].strip() or "Location",
                            "formatted_address": address,
                            "latitude": float(lat),
                            "longitude": float(lon),
                            "source": source.value,
                            "accuracy_meters": None,
                        }
                        _GEOCODE_CACHE[cache_key] = loc_obj
                        return StandardizedLocation(**loc_obj)
            except OlaMapsAuthenticationError:
                raise
            except OlaMapsError as exc:
                logger.debug("Ola Maps reverse geocode unavailable: %s", type(exc).__name__)

        # Check verified local hubs only after the configured provider.
        for hub in VERIFIED_LOCAL_HUBS:
            d_lat = (lat - hub["latitude"]) * 111000
            d_lon = (lon - hub["longitude"]) * 111000 * 0.877
            dist_m = (d_lat**2 + d_lon**2)**0.5
            if dist_m <= hub["radius_meters"]:
                loc_obj = {
                    "place_id": f"verified_{round(hub['latitude'], 4)}_{round(hub['longitude'], 4)}",
                    "name": hub["name"],
                    "formatted_address": hub["formatted_address"],
                    "latitude": lat,
                    "longitude": lon,
                    "source": source.value,
                    "accuracy_meters": None
                }
                _GEOCODE_CACHE[cache_key] = loc_obj
                return StandardizedLocation(**loc_obj)

        # OpenStreetMap Nominatim is a valid non-Google fallback.
        try:
            nom_url = f"https://nominatim.openstreetmap.org/reverse?lat={lat}&lon={lon}&format=json&addressdetails=1"
            req = urllib.request.Request(nom_url, headers={"User-Agent": self.user_agent})
            with urllib.request.urlopen(req, timeout=3.5) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                display_name = data.get("display_name", "")
                addr = data.get("address", {})

                # Extract concise name: building, landmark, road, or locality
                specific = (
                    addr.get("amenity") or
                    addr.get("building") or
                    addr.get("office") or
                    addr.get("community_centre") or
                    addr.get("shop") or
                    addr.get("leisure") or
                    addr.get("tourism") or
                    addr.get("railway")
                )
                road = addr.get("road") or addr.get("pedestrian") or addr.get("footway")
                sector = addr.get("neighbourhood") or addr.get("residential") or addr.get("quarter")
                suburb = addr.get("suburb") or addr.get("city_district") or addr.get("district")
                house_no = addr.get("house_number")

                if specific:
                    name = f"{specific}, {sector}" if (sector and sector.lower() not in specific.lower()) else specific
                elif house_no and road:
                    name = f"Plot {house_no}, {road}, {sector}" if sector else f"Plot {house_no}, {road}"
                elif road and sector:
                    name = f"{road}, {sector}"
                elif sector and suburb:
                    name = f"{sector}, {suburb}"
                elif sector:
                    name = sector
                elif road:
                    name = road
                elif suburb:
                    name = suburb
                else:
                    name = display_name.split(",")[0]

                loc_obj = {
                    "place_id": str(data.get("osm_id", "")),
                    "name": name,
                    "formatted_address": display_name,
                    "latitude": lat,
                    "longitude": lon,
                    "source": source.value,
                    "accuracy_meters": None
                }
                _GEOCODE_CACHE[cache_key] = loc_obj
                return StandardizedLocation(**loc_obj)
        except Exception as e:
            logger.debug(f"Nominatim reverse geocode error: {e}")

        # 3. Fallback to nearest station/landmark in DB if available
        if db:
            try:
                from backend.app.services.transit_service import haversine_distance_km
                nearest = None
                min_dist = float("inf")
                for s in db.query(TransitStation).limit(100):
                    d = haversine_distance_km(lat, lon, s.latitude, s.longitude)
                    if d < min_dist:
                        min_dist = d
                        nearest = s
                if nearest and min_dist < 2.0:
                    name = f"Near {nearest.name} Metro"
                    addr = f"{nearest.name}, {nearest.line_name} Line, Delhi NCR, India"
                    loc_obj = {
                        "place_id": f"metro_{nearest.id}",
                        "name": name,
                        "formatted_address": addr,
                        "latitude": lat,
                        "longitude": lon,
                        "source": source.value,
                        "accuracy_meters": None
                    }
                    _GEOCODE_CACHE[cache_key] = loc_obj
                    return StandardizedLocation(**loc_obj)
            except Exception:
                pass

        # 4. Final coordinate fallback
        return StandardizedLocation(
            name=f"Location ({round(lat, 4)}, {round(lon, 4)})",
            formatted_address=f"Geographic point at {round(lat, 6)}, {round(lon, 6)}",
            latitude=lat,
            longitude=lon,
            source=source,
            accuracy_meters=None
        )

    def geocode_address(self, address: str) -> List[StandardizedLocation]:
        """Forward geocode an address without replacing coordinates implicitly."""
        clean_address = address.strip() if isinstance(address, str) else ""
        if not clean_address:
            return []

        if ola_maps_adapter.is_configured:
            try:
                payload = ola_maps_adapter.geocode(clean_address)
                results = []
                for record in _provider_records(payload, ("results", "data")):
                    coords = _coordinate_pair(record)
                    text = _provider_text(record)
                    if coords is None or not text:
                        continue
                    latitude, longitude = coords
                    place_id = record.get("place_id") or record.get("placeId")
                    results.append(StandardizedLocation(
                        place_id=str(place_id) if place_id else None,
                        name=text.split(",")[0].strip() or text,
                        formatted_address=text,
                        latitude=latitude,
                        longitude=longitude,
                        source=LocationSource.MANUAL_ADDRESS,
                        accuracy_meters=None,
                    ))
                if results:
                    return results[:10]
            except OlaMapsError as exc:
                logger.debug("Ola Maps forward geocode unavailable: %s", type(exc).__name__)

        # Valid non-Google fallback for forward geocoding.
        try:
            encoded = urllib.parse.quote(clean_address)
            url = (
                "https://nominatim.openstreetmap.org/search?"
                f"q={encoded}&format=json&addressdetails=1&limit=5&countrycodes=in"
            )
            req = urllib.request.Request(url, headers={"User-Agent": self.user_agent})
            with urllib.request.urlopen(req, timeout=3.0) as resp:
                payload = json.loads(resp.read().decode("utf-8"))
            results = []
            for record in payload if isinstance(payload, list) else []:
                try:
                    latitude = float(record.get("lat"))
                    longitude = float(record.get("lon"))
                except (TypeError, ValueError):
                    continue
                if not _valid_coordinates(latitude, longitude):
                    continue
                text = record.get("display_name")
                if not isinstance(text, str) or not text.strip():
                    continue
                results.append(StandardizedLocation(
                    place_id=str(record.get("osm_id")) if record.get("osm_id") else None,
                    name=text.split(",")[0].strip(),
                    formatted_address=text,
                    latitude=latitude,
                    longitude=longitude,
                    source=LocationSource.MANUAL_ADDRESS,
                    accuracy_meters=None,
                ))
            return results[:10]
        except Exception as exc:
            logger.debug("Non-Google forward geocode fallback unavailable: %s", type(exc).__name__)
            return []

    def autocomplete_search(
        self,
        query: str,
        lat: Optional[float] = None,
        lon: Optional[float] = None,
        country: str = "in",
        db: Optional[Session] = None
    ) -> List[StandardizedLocation]:
        """
        Dynamic search across full addresses, streets, buildings, shops, malls,
        airports, railway stations, metro stations, bus stops, landmarks, and cities.
        Supports both English and Hindi.
        """
        clean_q = query.strip()
        if len(clean_q) < 2:
            return []
        if (lat is None) != (lon is None):
            return []
        if lat is not None and not _valid_coordinates(lat, lon):
            return []

        cache_key = f"{clean_q.lower()}_{country}_{round(lat or 0, 2)}_{round(lon or 0, 2)}"
        if cache_key in _AUTOCOMPLETE_CACHE:
            return [StandardizedLocation(**x) for x in _AUTOCOMPLETE_CACHE[cache_key]]

        results: List[StandardizedLocation] = []
        seen_coords = set()

        # Ola Maps is primary when configured. Details are requested only for
        # suggestions that lack usable coordinates and provide a place ID.
        if ola_maps_adapter.is_configured:
            try:
                location = f"{lat},{lon}" if lat is not None and lon is not None else None
                payload = ola_maps_adapter.autocomplete(clean_q, location=location)
                provider_results: List[StandardizedLocation] = []
                for raw_record in _provider_records(payload, ("predictions", "suggestions", "results")):
                    record = raw_record
                    if isinstance(record.get("placePrediction"), dict):
                        record = record["placePrediction"]
                    coords = _coordinate_pair(record)
                    place_id = record.get("place_id") or record.get("placeId") or record.get("place")
                    if coords is None and isinstance(place_id, str) and place_id:
                        detail_payload = ola_maps_adapter.place_details(place_id)
                        detail_records = _provider_records(detail_payload, ("result", "results", "data"))
                        if detail_records:
                            detail = detail_records[0]
                            coords = _coordinate_pair(detail)
                            record = {**record, **detail}
                    text = _provider_text(record)
                    if coords is None or not text:
                        continue
                    f_lat, f_lon = coords
                    coord_key = (round(f_lat, 6), round(f_lon, 6))
                    if coord_key in seen_coords:
                        continue
                    seen_coords.add(coord_key)
                    provider_results.append(StandardizedLocation(
                        place_id=str(place_id) if place_id else None,
                        name=text.split(",")[0].strip() or text,
                        formatted_address=text,
                        latitude=f_lat,
                        longitude=f_lon,
                        source=LocationSource.PLACES_AUTOCOMPLETE,
                        accuracy_meters=None,
                    ))
                if provider_results:
                    _AUTOCOMPLETE_CACHE[cache_key] = [item.model_dump() for item in provider_results[:10]]
                    return provider_results[:10]
            except OlaMapsError as exc:
                logger.debug("Ola Maps autocomplete unavailable: %s", type(exc).__name__)

        # 0. Check verified local hubs for keyword match (instant, exact street address)
        q_lower = clean_q.lower()
        for hub in VERIFIED_LOCAL_HUBS:
            if any(k in q_lower for k in hub.get("keywords", [])) or q_lower in hub["name"].lower() or q_lower in hub["formatted_address"].lower():
                coord_key = (round(hub["latitude"], 4), round(hub["longitude"], 4))
                if coord_key not in seen_coords:
                    seen_coords.add(coord_key)
                    results.append(StandardizedLocation(
                        place_id=f"hub_{round(hub['latitude'], 4)}",
                        name=hub["name"],
                        formatted_address=hub["formatted_address"],
                        latitude=round(hub["latitude"], 6),
                        longitude=round(hub["longitude"], 6),
                        source=LocationSource.PLACES_AUTOCOMPLETE,
                        accuracy_meters=None
                    ))

        # 1. Local Metro & Transit station match (instant, highly accurate)
        if db:
            try:
                q_lower = clean_q.lower()
                stations = db.query(TransitStation).filter(
                    TransitStation.name.ilike(f"%{clean_q}%")
                ).limit(5).all()

                for s in stations:
                    coord_key = (round(s.latitude, 4), round(s.longitude, 4))
                    if coord_key not in seen_coords:
                        seen_coords.add(coord_key)
                        results.append(StandardizedLocation(
                            place_id=f"dmrc_station_{s.id}",
                            name=f"{s.name} Metro Station",
                            formatted_address=f"{s.name} ({s.line_name} Line), Delhi NCR, India",
                            latitude=round(s.latitude, 6),
                            longitude=round(s.longitude, 6),
                            source=LocationSource.PLACES_AUTOCOMPLETE,
                            accuracy_meters=None
                        ))

                bus_stops = db.query(BusStop).filter(
                    BusStop.name.ilike(f"%{clean_q}%")
                ).limit(3).all()

                for b in bus_stops:
                    coord_key = (round(b.latitude, 4), round(b.longitude, 4))
                    if coord_key not in seen_coords:
                        seen_coords.add(coord_key)
                        results.append(StandardizedLocation(
                            place_id=f"dtc_bus_{b.id}",
                            name=f"{b.name} (Bus Stop)",
                            formatted_address=f"{b.name}, Delhi NCR, India",
                            latitude=round(b.latitude, 6),
                            longitude=round(b.longitude, 6),
                            source=LocationSource.PLACES_AUTOCOMPLETE,
                            accuracy_meters=None
                        ))
            except Exception as e:
                logger.debug(f"DB search error: {e}")

        # 2. Query Photon Geocoding Engine (Supports English + Hindi + Landmarks + Viewport Bias)
        try:
            bias_lat = lat if lat is not None else 28.6139
            bias_lon = lon if lon is not None else 77.2090
            encoded_q = urllib.parse.quote(clean_q)
            photon_url = f"https://photon.komoot.io/api/?q={encoded_q}&lat={bias_lat}&lon={bias_lon}&limit=8"

            req = urllib.request.Request(photon_url, headers={"User-Agent": self.user_agent})
            with urllib.request.urlopen(req, timeout=3.5) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                for feature in data.get("features", []):
                    props = feature.get("properties", {})
                    geom = feature.get("geometry", {})
                    coords = geom.get("coordinates", [])
                    if len(coords) < 2:
                        continue

                    f_lon, f_lat = float(coords[0]), float(coords[1])
                    coord_key = (round(f_lat, 4), round(f_lon, 4))
                    if coord_key in seen_coords:
                        continue
                    seen_coords.add(coord_key)

                    name = props.get("name") or clean_q
                    parts = []
                    for key in ["street", "suburb", "city", "state", "country"]:
                        if props.get(key):
                            parts.append(props[key])
                    fmt_addr = f"{name}, {', '.join(parts)}" if parts else name

                    results.append(StandardizedLocation(
                        place_id=str(props.get("osm_id") or ""),
                        name=name,
                        formatted_address=fmt_addr,
                        latitude=round(f_lat, 6),
                        longitude=round(f_lon, 6),
                        source=LocationSource.PLACES_AUTOCOMPLETE,
                        accuracy_meters=None
                    ))
        except Exception as e:
            logger.debug(f"Photon geocoding search error: {e}")

        # 3. Augment with OpenStreetMap Nominatim search for rich local landmarks
        if len(results) < 4:
            try:
                nom_q = urllib.parse.quote(clean_q)
                bias_lat = lat if lat is not None else 28.6139
                bias_lon = lon if lon is not None else 77.2090
                nom_url = (
                    f"https://nominatim.openstreetmap.org/search?q={nom_q}&format=json&addressdetails=1&limit=5&countrycodes=in"
                    f"&viewbox={round(bias_lon-0.5, 4)},{round(bias_lat+0.5, 4)},{round(bias_lon+0.5, 4)},{round(bias_lat-0.5, 4)}"
                )
                req = urllib.request.Request(nom_url, headers={"User-Agent": self.user_agent})
                with urllib.request.urlopen(req, timeout=3.0) as resp:
                    nom_data = json.loads(resp.read().decode("utf-8"))
                    for item in nom_data:
                        f_lat = float(item.get("lat", 0))
                        f_lon = float(item.get("lon", 0))
                        coord_key = (round(f_lat, 4), round(f_lon, 4))
                        if coord_key in seen_coords:
                            continue
                        seen_coords.add(coord_key)

                        disp_name = item.get("display_name", "")
                        addr = item.get("address", {})
                        short_name = (
                            addr.get("amenity") or
                            addr.get("suburb") or
                            addr.get("neighbourhood") or
                            addr.get("residential") or
                            addr.get("road") or
                            disp_name.split(",")[0]
                        )
                        results.append(StandardizedLocation(
                            place_id=str(item.get("osm_id", "")),
                            name=short_name,
                            formatted_address=disp_name,
                            latitude=round(f_lat, 6),
                            longitude=round(f_lon, 6),
                            source=LocationSource.PLACES_AUTOCOMPLETE,
                            accuracy_meters=None
                        ))
            except Exception as e:
                logger.debug(f"Nominatim search augment error: {e}")

        # Cache results
        _AUTOCOMPLETE_CACHE[cache_key] = [r.dict() for r in results[:10]]
        return results[:10]

geocoding_service = GeocodingService()
