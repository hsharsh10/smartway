from typing import Optional
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from backend.app.db.database import get_db
from backend.app.models.models import TransitStation, BusStop, TransitFareRule, ProviderVehicleCategory
from backend.app.services.bus_route_catalog import get_bus_route_detail, list_bus_routes
from backend.app.services.metro_route_catalog import (
    get_metro_line_detail,
    get_metro_network_map,
    list_metro_lines,
)
from backend.app.services.otd_bus_service import otd_bus_service

router = APIRouter(prefix="/transit", tags=["Transit"])

@router.get("/stations")
def list_stations(db: Session = Depends(get_db)):
    """Returns all Delhi NCR Metro stations with line associations, colors, and interchange flags."""
    stations = db.query(TransitStation).order_by(TransitStation.line_name, TransitStation.sequence_order).all()
    return [
        {
            "id": s.id,
            "name": s.name,
            "line_name": s.line_name,
            "line_color": s.line_color,
            "latitude": s.latitude,
            "longitude": s.longitude,
            "is_interchange": s.is_interchange,
            "interchange_lines": s.interchange_lines.split(",") if s.interchange_lines else []
        }
        for s in stations
    ]

@router.get("/bus-stops")
def list_bus_stops(db: Session = Depends(get_db)):
    """Returns major DTC bus stops and terminals."""
    stops = db.query(BusStop).all()
    return [
        {
            "id": b.id,
            "name": b.name,
            "latitude": b.latitude,
            "longitude": b.longitude,
            "routes": b.routes_serviced.split(", "),
            "is_terminal": b.is_terminal
        }
        for b in stops
    ]

@router.get("/fare-rules")
def get_transit_fare_rules(db: Session = Depends(get_db)):
    """Returns official DMRC and DTC distance slab fare rules."""
    rules = db.query(TransitFareRule).all()
    return rules

@router.get("/providers")
def get_provider_categories(db: Session = Depends(get_db)):
    """Returns registered ride-hailing and auto providers with tariff configurations."""
    cats = db.query(ProviderVehicleCategory).all()
    return cats

@router.get("/live-buses")
def get_live_buses(
    lat: float = 28.6328,
    lon: float = 77.2197,
    radius_km: float = 3.5,
    limit: int = 15,
    max_age_seconds: int = 180,
):
    """
    Returns real-time DTC and Cluster bus positions, operator types, registration numbers,
    routes, and arrival ETAs from the official Delhi Open Transit Data (OTD) GTFS-RT feed.
    """
    return otd_bus_service.get_live_buses_near(
        lat=lat, lon=lon, radius_km=radius_km, limit=limit, max_age_seconds=max_age_seconds
    )


@router.get("/bus-routes")
def get_bus_routes(q: Optional[str] = None):
    """Search or list Delhi NCR DTC & Cluster bus routes (BusPe / One Delhi style)."""
    return list_bus_routes(query=q)


@router.get("/bus-routes/{route_number}")
def get_bus_route(route_number: str):
    """Return ordered stops, Metro interchanges, fare slabs, polyline, and live buses for a bus route."""
    detail = get_bus_route_detail(route_number)
    if detail is None:
        raise HTTPException(status_code=404, detail=f"Bus route '{route_number}' not found")
    return detail


@router.get("/metro-routes")
def get_metro_routes(q: Optional[str] = None):
    """Search or list Delhi NCR Metro lines by line name, code, or station name."""
    return list_metro_lines(query=q)


@router.get("/metro-routes/network")
def get_metro_network():
    """Return all Delhi NCR Metro lines, polylines, and interchange hubs for the full network map."""
    return get_metro_network_map()


@router.get("/metro-routes/{line_id}")
def get_metro_route(line_id: str):
    """Return ordered stations, interchanges, DMRC fare slabs, and polyline for a Metro line."""
    detail = get_metro_line_detail(line_id)
    if detail is None:
        raise HTTPException(status_code=404, detail=f"Metro line '{line_id}' not found")
    return detail
