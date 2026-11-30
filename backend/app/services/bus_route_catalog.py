"""Curated Delhi NCR DTC & Cluster bus route catalog + GTFS route lookup (BusPe & One Delhi style)."""

from __future__ import annotations

import math
from collections import defaultdict
from functools import lru_cache
from typing import Any, Dict, List, Optional, Set, Tuple

from backend.app.services.dtc_gtfs import load_dtc_feed, load_shape_coords
from backend.app.services.geometry_service import get_bus_corridor_polyline
from backend.app.services.otd_bus_service import otd_bus_service


def _haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371.0
    dlat = math.radians(lat2 - lat1)
    dlon = math.radians(lon2 - lon1)
    a = (
        math.sin(dlat / 2.0) ** 2
        + math.cos(math.radians(lat1)) * math.cos(math.radians(lat2)) * math.sin(dlon / 2.0) ** 2
    )
    return r * (2.0 * math.atan2(math.sqrt(a), math.sqrt(1.0 - a)))


# Authentic Delhi NCR trunk bus corridors with real stop sequences & Metro interchanges
CURATED_DTC_ROUTES: Dict[str, Dict[str, Any]] = {
    "505": {
        "route_number": "505",
        "name": "Shivaji Stadium (CP) ↔ Mehrauli Terminal",
        "operator": "DTC",
        "service_type": "AC & Non-AC Low-Floor",
        "frequency_min": "8–12 min",
        "stops": [
            {"name": "Connaught Place / Shivaji Stadium Terminal", "latitude": 28.6298, "longitude": 77.2118, "metro_interchange": "Airport Express / Yellow & Blue (Rajiv Chowk)"},
            {"name": "Patel Chowk", "latitude": 28.6229, "longitude": 77.2139, "metro_interchange": "Yellow Line"},
            {"name": "Udyog Bhawan", "latitude": 28.6117, "longitude": 77.2119, "metro_interchange": "Yellow Line"},
            {"name": "Jor Bagh", "latitude": 28.5877, "longitude": 77.2121, "metro_interchange": "Yellow Line"},
            {"name": "Dilli Haat - INA", "latitude": 28.5744, "longitude": 77.2098, "metro_interchange": "Yellow & Pink Line"},
            {"name": "AIIMS / Safdarjung Hospital", "latitude": 28.5685, "longitude": 77.2081, "metro_interchange": "Yellow Line (AIIMS)"},
            {"name": "Green Park", "latitude": 28.5588, "longitude": 77.2065, "metro_interchange": "Yellow Line"},
            {"name": "Hauz Khas", "latitude": 28.5433, "longitude": 77.2066, "metro_interchange": "Yellow & Magenta Line"},
            {"name": "IIT Delhi Gate", "latitude": 28.5458, "longitude": 77.1926, "metro_interchange": "Magenta Line"},
            {"name": "Qutab Minar", "latitude": 28.5130, "longitude": 77.1865, "metro_interchange": "Yellow Line"},
            {"name": "Mehrauli Bus Terminal", "latitude": 28.5175, "longitude": 77.1850, "metro_interchange": "Yellow Line (Qutab Minar)"},
        ],
    },
    "534": {
        "route_number": "534",
        "name": "Anand Vihar ISBT ↔ Mehrauli Terminal",
        "operator": "DTC / Cluster",
        "service_type": "AC & Non-AC Trunk",
        "frequency_min": "6–10 min",
        "stops": [
            {"name": "Anand Vihar ISBT", "latitude": 28.6475, "longitude": 77.3159, "metro_interchange": "Blue & Pink Line"},
            {"name": "Mayur Vihar Phase 1", "latitude": 28.6044, "longitude": 77.2943, "metro_interchange": "Blue & Pink Line"},
            {"name": "Ashram Chowk", "latitude": 28.5714, "longitude": 77.2584, "metro_interchange": "Pink Line"},
            {"name": "Lajpat Nagar Central Market", "latitude": 28.5706, "longitude": 77.2375, "metro_interchange": "Violet & Pink Line"},
            {"name": "Nehru Place Bus Terminal", "latitude": 28.5492, "longitude": 77.2525, "metro_interchange": "Violet Line"},
            {"name": "Greater Kailash / Chirag Delhi", "latitude": 28.5387, "longitude": 77.2290, "metro_interchange": "Magenta Line"},
            {"name": "Saket / Malviya Nagar", "latitude": 28.5289, "longitude": 77.2055, "metro_interchange": "Yellow Line"},
            {"name": "Mehrauli Bus Terminal", "latitude": 28.5175, "longitude": 77.1850, "metro_interchange": "Yellow Line (Qutab Minar)"},
        ],
    },
    "522": {
        "route_number": "522",
        "name": "Ambedkar Nagar ↔ Connaught Place / Inderlok",
        "operator": "DTC",
        "service_type": "AC & Non-AC Low-Floor",
        "frequency_min": "8–12 min",
        "stops": [
            {"name": "Ambedkar Nagar Terminal", "latitude": 28.5186, "longitude": 77.2336, "metro_interchange": ""},
            {"name": "Saket Metro / Malviya Nagar", "latitude": 28.5245, "longitude": 77.2070, "metro_interchange": "Yellow Line"},
            {"name": "Hauz Khas / Panchsheel", "latitude": 28.5433, "longitude": 77.2066, "metro_interchange": "Yellow & Magenta Line"},
            {"name": "AIIMS / Safdarjung Hospital", "latitude": 28.5685, "longitude": 77.2081, "metro_interchange": "Yellow Line"},
            {"name": "Lodhi Road / India Habitat Centre", "latitude": 28.5897, "longitude": 77.2249, "metro_interchange": "Violet Line (JLN Stadium)"},
            {"name": "India Gate / Patiala House", "latitude": 28.6134, "longitude": 77.2315, "metro_interchange": "Blue & Violet Line (Mandi House)"},
            {"name": "Connaught Place / Shivaji Stadium Terminal", "latitude": 28.6298, "longitude": 77.2118, "metro_interchange": "Yellow & Blue Line (Rajiv Chowk)"},
        ],
    },
    "543": {
        "route_number": "543",
        "name": "Anand Vihar ISBT ↔ AIIMS / Safdarjung",
        "operator": "DTC",
        "service_type": "AC & Non-AC Low-Floor",
        "frequency_min": "10–15 min",
        "stops": [
            {"name": "Anand Vihar ISBT", "latitude": 28.6475, "longitude": 77.3159, "metro_interchange": "Blue & Pink Line"},
            {"name": "Karkardooma Court", "latitude": 28.6486, "longitude": 77.3052, "metro_interchange": "Blue & Pink Line"},
            {"name": "ITO Crossing", "latitude": 28.6285, "longitude": 77.2415, "metro_interchange": "Violet Line"},
            {"name": "Sarai Kale Khan ISBT", "latitude": 28.5889, "longitude": 77.2558, "metro_interchange": "Pink Line"},
            {"name": "Lajpat Nagar Central Market", "latitude": 28.5706, "longitude": 77.2375, "metro_interchange": "Violet & Pink Line"},
            {"name": "South Extension", "latitude": 28.5686, "longitude": 77.2208, "metro_interchange": "Pink Line"},
            {"name": "AIIMS / Safdarjung Hospital", "latitude": 28.5685, "longitude": 77.2081, "metro_interchange": "Yellow Line"},
        ],
    },
    "724": {
        "route_number": "724",
        "name": "Uttam Nagar Terminal ↔ Nehru Place Terminal",
        "operator": "DTC / Cluster",
        "service_type": "AC & Non-AC Trunk",
        "frequency_min": "8–12 min",
        "stops": [
            {"name": "Uttam Nagar Bus Terminal", "latitude": 28.6219, "longitude": 77.0588, "metro_interchange": "Blue Line (Uttam Nagar East)"},
            {"name": "Janakpuri West", "latitude": 28.6295, "longitude": 77.0777, "metro_interchange": "Blue & Magenta Line"},
            {"name": "Dhaula Kuan Intersection", "latitude": 28.5915, "longitude": 77.1614, "metro_interchange": "Airport Express & Pink Line"},
            {"name": "AIIMS / Safdarjung Hospital", "latitude": 28.5685, "longitude": 77.2081, "metro_interchange": "Yellow Line"},
            {"name": "Lajpat Nagar Central Market", "latitude": 28.5706, "longitude": 77.2375, "metro_interchange": "Violet & Pink Line"},
            {"name": "Nehru Place Bus Terminal", "latitude": 28.5492, "longitude": 77.2525, "metro_interchange": "Violet Line"},
        ],
    },
    "725": {
        "route_number": "725",
        "name": "Connaught Place (Shivaji Stadium) ↔ Uttam Nagar",
        "operator": "DTC",
        "service_type": "AC & Non-AC",
        "frequency_min": "12–15 min",
        "stops": [
            {"name": "Connaught Place / Shivaji Stadium Terminal", "latitude": 28.6298, "longitude": 77.2118, "metro_interchange": "Airport Express / Yellow & Blue"},
            {"name": "Teen Murti / Chanakyapuri", "latitude": 28.6033, "longitude": 77.1986, "metro_interchange": ""},
            {"name": "Dhaula Kuan Intersection", "latitude": 28.5915, "longitude": 77.1614, "metro_interchange": "Airport Express & Pink Line"},
            {"name": "Delhi Cantt", "latitude": 28.6003, "longitude": 77.1277, "metro_interchange": "Pink Line"},
            {"name": "Janakpuri East", "latitude": 28.6329, "longitude": 77.0867, "metro_interchange": "Blue Line"},
            {"name": "Uttam Nagar Bus Terminal", "latitude": 28.6219, "longitude": 77.0588, "metro_interchange": "Blue Line"},
        ],
    },
    "425": {
        "route_number": "425",
        "name": "Nehru Place Terminal ↔ Kashmere Gate ISBT",
        "operator": "DTC",
        "service_type": "AC & Non-AC",
        "frequency_min": "10–14 min",
        "stops": [
            {"name": "Nehru Place Bus Terminal", "latitude": 28.5492, "longitude": 77.2525, "metro_interchange": "Violet Line"},
            {"name": "Lajpat Nagar Central Market", "latitude": 28.5706, "longitude": 77.2375, "metro_interchange": "Violet & Pink Line"},
            {"name": "India Gate", "latitude": 28.6129, "longitude": 77.2295, "metro_interchange": "Violet Line (Central Secretariat)"},
            {"name": "ITO Crossing", "latitude": 28.6285, "longitude": 77.2415, "metro_interchange": "Violet Line"},
            {"name": "Delhi Gate", "latitude": 28.6406, "longitude": 77.2408, "metro_interchange": "Violet Line"},
            {"name": "Kashmere Gate ISBT", "latitude": 28.6678, "longitude": 77.2281, "metro_interchange": "Red, Yellow & Violet Line"},
        ],
    },
    "433": {
        "route_number": "433",
        "name": "Nehru Place ↔ Connaught Place / New Delhi Rly Stn",
        "operator": "DTC",
        "service_type": "AC & Non-AC",
        "frequency_min": "10–15 min",
        "stops": [
            {"name": "Nehru Place Bus Terminal", "latitude": 28.5492, "longitude": 77.2525, "metro_interchange": "Violet Line"},
            {"name": "Lajpat Nagar Central Market", "latitude": 28.5706, "longitude": 77.2375, "metro_interchange": "Violet & Pink Line"},
            {"name": "AIIMS / Safdarjung Hospital", "latitude": 28.5685, "longitude": 77.2081, "metro_interchange": "Yellow Line"},
            {"name": "Central Secretariat", "latitude": 28.6147, "longitude": 77.2119, "metro_interchange": "Yellow & Violet Line"},
            {"name": "Connaught Place / Shivaji Stadium Terminal", "latitude": 28.6298, "longitude": 77.2118, "metro_interchange": "Yellow & Blue Line"},
            {"name": "New Delhi Railway Station", "latitude": 28.6431, "longitude": 77.2219, "metro_interchange": "Yellow & Airport Express"},
        ],
    },
    "604": {
        "route_number": "604",
        "name": "Chhatarpur / Mehrauli ↔ Connaught Place",
        "operator": "DTC / EV",
        "service_type": "Electric AC Low-Floor",
        "frequency_min": "10–15 min",
        "stops": [
            {"name": "Mehrauli Bus Terminal", "latitude": 28.5175, "longitude": 77.1850, "metro_interchange": "Yellow Line (Qutab Minar)"},
            {"name": "Vasant Kunj Sector B", "latitude": 28.5262, "longitude": 77.1559, "metro_interchange": ""},
            {"name": "Munirka / JNU", "latitude": 28.5579, "longitude": 77.1741, "metro_interchange": "Magenta Line"},
            {"name": "Dhaula Kuan Intersection", "latitude": 28.5915, "longitude": 77.1614, "metro_interchange": "Airport Express & Pink Line"},
            {"name": "Connaught Place / Shivaji Stadium Terminal", "latitude": 28.6298, "longitude": 77.2118, "metro_interchange": "Yellow & Blue Line"},
        ],
    },
    "100": {
        "route_number": "100",
        "name": "Azadpur Terminal ↔ Connaught Place / Kendriya Terminal",
        "operator": "DTC",
        "service_type": "AC & Non-AC",
        "frequency_min": "8–12 min",
        "stops": [
            {"name": "Azadpur Bus Terminal", "latitude": 28.7073, "longitude": 77.1770, "metro_interchange": "Yellow & Pink Line"},
            {"name": "Model Town", "latitude": 28.7027, "longitude": 77.1939, "metro_interchange": "Yellow Line"},
            {"name": "GTB Nagar / Vishwavidyalaya", "latitude": 28.6980, "longitude": 77.2065, "metro_interchange": "Yellow Line"},
            {"name": "Kashmere Gate ISBT", "latitude": 28.6678, "longitude": 77.2281, "metro_interchange": "Red, Yellow & Violet Line"},
            {"name": "New Delhi Railway Station", "latitude": 28.6431, "longitude": 77.2219, "metro_interchange": "Yellow & Airport Express"},
            {"name": "Connaught Place / Shivaji Stadium Terminal", "latitude": 28.6298, "longitude": 77.2118, "metro_interchange": "Yellow & Blue Line"},
        ],
    },
    "185": {
        "route_number": "185",
        "name": "Burari Chowk ↔ Connaught Place / Kendriya Terminal",
        "operator": "DTC / Cluster",
        "service_type": "AC & Non-AC",
        "frequency_min": "10–15 min",
        "stops": [
            {"name": "Burari Chowk", "latitude": 28.7327, "longitude": 77.2007, "metro_interchange": "Pink & Magenta Extension (Nearby)"},
            {"name": "Azadpur Bus Terminal", "latitude": 28.7073, "longitude": 77.1770, "metro_interchange": "Yellow & Pink Line"},
            {"name": "Model Town", "latitude": 28.7027, "longitude": 77.1939, "metro_interchange": "Yellow Line"},
            {"name": "GTB Nagar / Vishwavidyalaya", "latitude": 28.6980, "longitude": 77.2065, "metro_interchange": "Yellow Line"},
            {"name": "Civil Lines", "latitude": 28.6773, "longitude": 77.2248, "metro_interchange": "Yellow Line"},
            {"name": "Kashmere Gate ISBT", "latitude": 28.6678, "longitude": 77.2281, "metro_interchange": "Red, Yellow & Violet Line"},
            {"name": "ITO Crossing", "latitude": 28.6285, "longitude": 77.2415, "metro_interchange": "Violet Line"},
            {"name": "Central Secretariat", "latitude": 28.6147, "longitude": 77.2119, "metro_interchange": "Yellow & Violet Line"},
            {"name": "Connaught Place / Shivaji Stadium Terminal", "latitude": 28.6298, "longitude": 77.2118, "metro_interchange": "Yellow & Blue Line"},
        ],
    },
    "901": {
        "route_number": "901",
        "name": "Rohini Sector 1 / Avantika ↔ Kashmere Gate ISBT",
        "operator": "DTC / Cluster",
        "service_type": "AC & Non-AC",
        "frequency_min": "8–12 min",
        "stops": [
            {"name": "Rohini Sector 1 / Avantika Terminal", "latitude": 28.7125, "longitude": 77.1065, "metro_interchange": "Red Line (Rohini West)"},
            {"name": "Pitampura Madhuban Chowk", "latitude": 28.7032, "longitude": 77.1322, "metro_interchange": "Red Line"},
            {"name": "Netaji Subhash Place", "latitude": 28.6958, "longitude": 77.1528, "metro_interchange": "Red & Pink Line"},
            {"name": "Azadpur Bus Terminal", "latitude": 28.7073, "longitude": 77.1770, "metro_interchange": "Yellow & Pink Line"},
            {"name": "Kashmere Gate ISBT", "latitude": 28.6678, "longitude": 77.2281, "metro_interchange": "Red, Yellow & Violet Line"},
        ],
    },
    "34": {
        "route_number": "34",
        "name": "Noida Sector 37 ↔ Connaught Place / Shivaji Stadium",
        "operator": "DTC",
        "service_type": "AC & Non-AC",
        "frequency_min": "12–18 min",
        "stops": [
            {"name": "Noida Sector 37 Bus Stand", "latitude": 28.5645, "longitude": 77.3346, "metro_interchange": "Blue & Magenta (Botanical Garden)"},
            {"name": "Mayur Vihar Phase 1", "latitude": 28.6044, "longitude": 77.2943, "metro_interchange": "Blue & Pink Line"},
            {"name": "Akshardham", "latitude": 28.6180, "longitude": 77.2794, "metro_interchange": "Blue Line"},
            {"name": "ITO Crossing", "latitude": 28.6285, "longitude": 77.2415, "metro_interchange": "Violet Line"},
            {"name": "Connaught Place / Shivaji Stadium Terminal", "latitude": 28.6298, "longitude": 77.2118, "metro_interchange": "Yellow & Blue Line"},
        ],
    },
    "DTC-NCR-111": {
        "route_number": "DTC-NCR-111",
        "name": "Cyber Hub Gurugram ↔ Connaught Place",
        "operator": "DTC / NCR Interstate",
        "service_type": "AC NCR Express",
        "frequency_min": "15–20 min",
        "stops": [
            {"name": "Cyber Hub / Shankar Chowk Gurgaon", "latitude": 28.4981, "longitude": 77.0894, "metro_interchange": "Rapid Metro (Cyber City)"},
            {"name": "Mahipalpur Crossing", "latitude": 28.5453, "longitude": 77.1268, "metro_interchange": "Airport Express (Aerocity)"},
            {"name": "Dhaula Kuan Intersection", "latitude": 28.5915, "longitude": 77.1614, "metro_interchange": "Airport Express & Pink Line"},
            {"name": "Connaught Place / Shivaji Stadium Terminal", "latitude": 28.6298, "longitude": 77.2118, "metro_interchange": "Yellow & Blue Line"},
        ],
    },
    "539": {
        "route_number": "539",
        "name": "Badarpur Terminal ↔ Connaught Place / Shivaji Stadium",
        "operator": "DTC / Cluster",
        "service_type": "AC & Non-AC Trunk",
        "frequency_min": "10–15 min",
        "stops": [
            {"name": "Badarpur Border Terminal", "latitude": 28.5021, "longitude": 77.2951, "metro_interchange": "Violet Line (Badarpur Border)"},
            {"name": "Sarita Vihar / Mohan Estate", "latitude": 28.5248, "longitude": 77.2906, "metro_interchange": "Violet Line"},
            {"name": "Nehru Place Bus Terminal", "latitude": 28.5492, "longitude": 77.2525, "metro_interchange": "Violet Line"},
            {"name": "Lajpat Nagar Central Market", "latitude": 28.5706, "longitude": 77.2375, "metro_interchange": "Violet & Pink Line"},
            {"name": "Mandi House", "latitude": 28.6264, "longitude": 77.2389, "metro_interchange": "Blue & Violet Line"},
            {"name": "ITO Crossing", "latitude": 28.6285, "longitude": 77.2415, "metro_interchange": "Violet Line"},
            {"name": "Delhi Gate / Daryaganj", "latitude": 28.6406, "longitude": 77.2408, "metro_interchange": "Violet Line"},
            {"name": "Kashmere Gate ISBT", "latitude": 28.6678, "longitude": 77.2281, "metro_interchange": "Red, Yellow & Violet Line"},
            {"name": "New Delhi Railway Station", "latitude": 28.6431, "longitude": 77.2219, "metro_interchange": "Yellow & Airport Express"},
            {"name": "Connaught Place / Shivaji Stadium Terminal", "latitude": 28.6298, "longitude": 77.2118, "metro_interchange": "Yellow & Blue Line"},
        ],
    },
    "761": {
        "route_number": "761",
        "name": "Uttam Nagar Terminal ↔ Azadpur Terminal",
        "operator": "DTC / Cluster",
        "service_type": "AC & Non-AC",
        "frequency_min": "10–14 min",
        "stops": [
            {"name": "Uttam Nagar Bus Terminal", "latitude": 28.6219, "longitude": 77.0588, "metro_interchange": "Blue Line"},
            {"name": "Janakpuri West", "latitude": 28.6295, "longitude": 77.0777, "metro_interchange": "Blue & Magenta Line"},
            {"name": "Rajouri Garden", "latitude": 28.6492, "longitude": 77.1226, "metro_interchange": "Blue & Pink Line"},
            {"name": "Punjabi Bagh West", "latitude": 28.6658, "longitude": 77.1306, "metro_interchange": "Green & Pink Line"},
            {"name": "Netaji Subhash Place", "latitude": 28.6958, "longitude": 77.1528, "metro_interchange": "Red & Pink Line"},
            {"name": "Azadpur Bus Terminal", "latitude": 28.7073, "longitude": 77.1770, "metro_interchange": "Yellow & Pink Line"},
        ],
    },
}


def _gtfs_routes_summary() -> Dict[str, Dict[str, Any]]:
    feed = load_dtc_feed()
    if not feed:
        return {}
    by_route: Dict[str, Tuple[int, Tuple[int, ...]]] = {}
    for route_no, stop_seq in feed.patterns:
        prev = by_route.get(route_no)
        if prev is None or len(stop_seq) > prev[0]:
            by_route[route_no] = (len(stop_seq), stop_seq)
    route_meta = getattr(feed, "route_meta", {})
    route_shapes = getattr(feed, "route_shapes", {})
    items: Dict[str, Dict[str, Any]] = {}
    for route_no, (_, stop_seq) in by_route.items():
        stops = [
            {
                "name": feed.stops[sid].name,
                "latitude": feed.stops[sid].latitude,
                "longitude": feed.stops[sid].longitude,
                "metro_interchange": "",
            }
            for sid in stop_seq
            if sid in feed.stops
        ]
        if len(stops) >= 2:
            agency_id, _, route_desc = route_meta.get(route_no, ("", "", ""))
            operator = (
                "DTC (GTFS)" if agency_id == "DTC"
                else "Cluster / DIMTS (GTFS)" if agency_id == "DIMTS"
                else "DTC / Cluster (GTFS)"
            )
            items[route_no] = {
                "route_number": route_no,
                "name": route_desc or f"{stops[0]['name']} ↔ {stops[-1]['name']}",
                "operator": operator,
                "service_type": "GTFS Official Schedule",
                "frequency_min": "Live Feed",
                "shape_id": route_shapes.get(route_no, ""),
                "stops": stops,
            }
    return items


@lru_cache(maxsize=1)
def _all_routes() -> Dict[str, Dict[str, Any]]:
    combined = dict(CURATED_DTC_ROUTES)
    combined.update(_gtfs_routes_summary())
    return combined


@lru_cache(maxsize=1)
def _get_interchange_index() -> Tuple[
    Dict[str, Set[str]],
    Dict[Tuple[int, int], List[Tuple[float, float, str]]],
    Dict[str, int],
]:
    """Build name + 0.5km spatial grid index so interchange lookups stay O(1) across 1,500+ routes."""
    routes = _all_routes()
    by_name: Dict[str, Set[str]] = defaultdict(set)
    grid: Dict[Tuple[int, int], List[Tuple[float, float, str]]] = defaultdict(list)

    for rno, info in routes.items():
        for s in info["stops"]:
            by_name[s["name"].strip().lower()].add(rno)
            cell = (round(s["latitude"] * 200), round(s["longitude"] * 200))
            grid[cell].append((s["latitude"], s["longitude"], rno))

    route_conn_counts: Dict[str, int] = {}
    for rno, info in routes.items():
        connected: Set[str] = set()
        for s in info["stops"]:
            connected.update(by_name.get(s["name"].strip().lower(), ()))
            clat = round(s["latitude"] * 200)
            clon = round(s["longitude"] * 200)
            lat, lon = s["latitude"], s["longitude"]
            for di in (-1, 0, 1):
                for dj in (-1, 0, 1):
                    for olat, olon, orno in grid.get((clat + di, clon + dj), ()):
                        if orno != rno and orno not in connected:
                            if _haversine_km(lat, lon, olat, olon) <= 0.45:
                                connected.add(orno)
        connected.discard(rno)
        route_conn_counts[rno] = len(connected)

    return by_name, grid, route_conn_counts


def _stop_bus_interchanges(
    routes: Dict[str, Dict[str, Any]],
    current_route_no: str,
    stop: Dict[str, Any],
) -> List[str]:
    """Find other bus routes stopping at the same stop (by name or <= 0.45 km proximity)."""
    by_name, grid, _ = _get_interchange_index()
    target_name = stop["name"].strip().lower()
    lat = stop["latitude"]
    lon = stop["longitude"]

    matched: Set[str] = set(by_name.get(target_name, ()))
    clat = round(lat * 200)
    clon = round(lon * 200)
    for di in (-1, 0, 1):
        for dj in (-1, 0, 1):
            for olat, olon, orno in grid.get((clat + di, clon + dj), ()):
                if orno != current_route_no and orno not in matched:
                    if _haversine_km(lat, lon, olat, olon) <= 0.45:
                        matched.add(orno)

    matched.discard(current_route_no)
    matches = sorted(matched, key=lambda r: (0 if r in CURATED_DTC_ROUTES else 1, r))
    return matches


def list_bus_routes(query: Optional[str] = None, limit: int = 150) -> List[Dict[str, Any]]:
    """List or search DTC/Cluster bus routes by number, stop name, or interchange."""
    q = (query or "").strip().lower()
    routes = _all_routes()
    _, _, conn_counts = _get_interchange_index()
    results = []
    for key, info in routes.items():
        stops = info["stops"]
        if q:
            haystack = " ".join(
                [info["route_number"], info["name"], info["operator"]]
                + [s["name"] for s in stops]
                + [s.get("metro_interchange", "") for s in stops]
            ).lower()
            if q not in haystack:
                continue
        results.append({
            "route_number": info["route_number"],
            "name": info["name"],
            "operator": info["operator"],
            "service_type": info["service_type"],
            "frequency_min": info["frequency_min"],
            "stop_count": len(stops),
            "origin": stops[0]["name"],
            "destination": stops[-1]["name"],
            "bus_connections": conn_counts.get(info["route_number"], 0),
            "metro_connections": sum(1 for s in stops if s.get("metro_interchange")),
            "stops_preview": [s["name"] for s in stops[:5]],
        })
    results.sort(
        key=lambda item: (
            0 if q and item["route_number"].lower() == q else 1,
            0 if item["route_number"] in CURATED_DTC_ROUTES else 1,
            item["route_number"],
        )
    )
    return results[:limit] if limit > 0 else results


def get_bus_route_detail(route_number: str) -> Optional[Dict[str, Any]]:
    """Return BusPe-style route detail: ordered stops, road polyline, fares, bus interchanges, and live OTD buses."""
    routes = _all_routes()
    key = route_number.strip()
    info = routes.get(key)
    if info is None:
        lower_map = {k.lower(): v for k, v in routes.items()}
        info = lower_map.get(key.lower())
    if info is None:
        return None

    stops = info["stops"]
    shape_coords = load_shape_coords(info.get("shape_id", "")) if info.get("shape_id") else []
    if len(shape_coords) >= 2:
        polyline_coords = shape_coords
        dist_km = round(
            sum(_haversine_km(a[0], a[1], b[0], b[1]) for a, b in zip(shape_coords, shape_coords[1:])),
            1,
        )
        total_dur_s = 0.0
    else:
        total_dist_m, total_dur_s, polyline_coords = get_bus_corridor_polyline(stops)
        dist_km = round(total_dist_m / 1000.0, 1) if total_dist_m > 0 else round(
            sum(_haversine_km(a["latitude"], a["longitude"], b["latitude"], b["longitude"]) for a, b in zip(stops, stops[1:])),
            1,
        )

    # Live buses currently operating near stops of this route
    try:
        live_buses = otd_bus_service.get_live_buses_along_stops(stops, radius_km=1.5, limit=15)
    except Exception:
        live_buses = []

    return {
        "route_number": info["route_number"],
        "name": info["name"],
        "operator": info["operator"],
        "service_type": info["service_type"],
        "frequency_min": info["frequency_min"],
        "total_distance_km": dist_km,
        "estimated_end_to_end_min": max(15, round(total_dur_s / 60.0)) if total_dur_s > 0 else max(15, round(dist_km * 3.0)),
        "fares": {
            "non_ac_slabs": "₹5 (0–4km) · ₹10 (4–10km) · ₹15 (>10km)",
            "ac_slabs": "₹10 (0–4km) · ₹15 (4–8km) · ₹20 (8–12km) · ₹25 (>12km)",
            "one_delhi_qr": "10% instant discount on One Delhi QR tickets",
            "pink_pass": "₹0 Free for women commuters (Pink Pass)",
        },
        "stops": [
            {
                "sequence": idx + 1,
                "name": s["name"],
                "latitude": s["latitude"],
                "longitude": s["longitude"],
                "bus_interchanges": _stop_bus_interchanges(routes, info["route_number"], s),
                "metro_interchange": s.get("metro_interchange") or None,
                "is_terminal": idx == 0 or idx == len(stops) - 1,
            }
            for idx, s in enumerate(stops)
        ],
        "polyline_coordinates": polyline_coords,
        "live_buses": live_buses,
    }


def find_route_stops_between(
    route_number: str,
    orig_lat: float,
    orig_lon: float,
    dest_lat: float,
    dest_lon: float,
) -> Optional[Dict[str, Any]]:
    """Return nearest boarding/alighting stops and intermediate stop names along a catalog route."""
    info = _all_routes().get(route_number)
    if not info:
        return None
    stops = info["stops"]
    if len(stops) < 2:
        return None

    orig_idx = min(range(len(stops)), key=lambda i: _haversine_km(orig_lat, orig_lon, stops[i]["latitude"], stops[i]["longitude"]))
    dest_idx = min(range(len(stops)), key=lambda i: _haversine_km(dest_lat, dest_lon, stops[i]["latitude"], stops[i]["longitude"]))
    if orig_idx == dest_idx:
        section = stops
    elif orig_idx < dest_idx:
        section = stops[orig_idx : dest_idx + 1]
    else:
        section = list(reversed(stops[dest_idx : orig_idx + 1]))

    return {
        "boarding_stop": section[0]["name"],
        "destination_stop": section[-1]["name"],
        "intermediate_stops": [s["name"] for s in section[1:-1]],
        "total_route_stops": len(stops),
    }
