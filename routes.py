"""FastAPI routes and endpoints for Ticket Dashboard."""

from fastapi import FastAPI, APIRouter, Request, HTTPException
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel
from typing import Optional
from datetime import datetime, timedelta
import json
import logging

from db_operations import Database
from config_loader import Config

logger = logging.getLogger(__name__)


# ==================== Pydantic Models ====================

class CityCreate(BaseModel):
    name: str


class CityUpdate(BaseModel):
    name: str
    enabled: bool


class AreaCreate(BaseModel):
    name: str
    wkt: str


class AreaUpdate(BaseModel):
    name: str
    wkt: str
    enabled: bool


# ==================== Router Setup ====================

router = APIRouter()
templates = Jinja2Templates(directory="templates")


def get_db(request: Request) -> Database:
    """Get database instance from app state."""
    return request.app.state.database


def get_config(request: Request) -> Config:
    """Get config instance from app state."""
    return request.app.state.config


# ==================== HTML Routes ====================

@router.get("/", response_class=HTMLResponse)
async def index(request: Request):
    """Main dashboard page."""
    db = get_db(request)
    config = get_config(request)

    display_cities = await db.get_display_cities()
    notification_areas = await db.get_notification_areas()
    bookmarked_tickets = await db.get_bookmarked_tickets()

    return templates.TemplateResponse(
        "index.html",
        {
            "request": request,
            "display_cities": display_cities,
            "notification_areas": notification_areas,
            "bookmarked_tickets": bookmarked_tickets,
            "config": config,
        },
    )


@router.get("/health", response_class=HTMLResponse)
async def health(request: Request):
    """Detailed health/status page."""
    db = get_db(request)
    config = get_config(request)

    stats = await db.get_stats()
    recent_polls = await db.get_recent_poll_runs(limit=20)
    display_cities = await db.get_display_cities()
    notification_areas = await db.get_notification_areas()

    return templates.TemplateResponse(
        "health.html",
        {
            "request": request,
            "stats": stats,
            "recent_polls": recent_polls,
            "display_cities": display_cities,
            "notification_areas": notification_areas,
            "config": config,
        },
    )


# ==================== Display Cities API ====================

@router.get("/api/display-cities")
async def list_display_cities(request: Request):
    """List all display cities."""
    db = get_db(request)
    cities = await db.get_display_cities()
    return {"cities": cities}


@router.post("/api/display-cities", status_code=201)
async def create_display_city(request: Request, city: CityCreate):
    """Create a new display city."""
    db = get_db(request)

    try:
        city_id = await db.create_display_city(city.name)
        return {"id": city_id, "name": city.name}
    except Exception as e:
        if "UNIQUE constraint failed" in str(e):
            raise HTTPException(status_code=409, detail="City name already exists")
        raise


@router.put("/api/display-cities/{city_id}")
async def update_display_city(request: Request, city_id: int, city: CityUpdate):
    """Update a display city."""
    db = get_db(request)

    success = await db.update_display_city(city_id, city.name, city.enabled)
    if not success:
        raise HTTPException(status_code=404, detail="Display city not found")

    return {"id": city_id, "name": city.name, "enabled": city.enabled}


@router.delete("/api/display-cities/{city_id}")
async def delete_display_city(request: Request, city_id: int):
    """Delete a display city."""
    db = get_db(request)
    success = await db.delete_display_city(city_id)
    if not success:
        raise HTTPException(status_code=404, detail="Display city not found")
    return {"deleted": True}


# ==================== Notification Areas API ====================

@router.get("/api/notification-areas")
async def list_notification_areas(request: Request):
    """List all notification areas."""
    db = get_db(request)
    areas = await db.get_notification_areas()
    return {"areas": areas}


@router.post("/api/notification-areas", status_code=201)
async def create_notification_area(request: Request, area: AreaCreate):
    """Create a new notification area."""
    from shapely import wkt as shapely_wkt

    db = get_db(request)

    # Validate WKT
    try:
        geom = shapely_wkt.loads(area.wkt)
        if not geom.is_valid:
            raise HTTPException(status_code=400, detail="Invalid WKT geometry")
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Invalid WKT: {str(e)}")

    try:
        area_id = await db.create_notification_area(area.name, area.wkt)
        return {"id": area_id, "name": area.name, "wkt": area.wkt}
    except Exception as e:
        if "UNIQUE constraint failed" in str(e):
            raise HTTPException(status_code=409, detail="Area name already exists")
        raise


@router.put("/api/notification-areas/{area_id}")
async def update_notification_area(request: Request, area_id: int, area: AreaUpdate):
    """Update a notification area."""
    from shapely import wkt as shapely_wkt

    db = get_db(request)

    # Validate WKT
    try:
        geom = shapely_wkt.loads(area.wkt)
        if not geom.is_valid:
            raise HTTPException(status_code=400, detail="Invalid WKT geometry")
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Invalid WKT: {str(e)}")

    success = await db.update_notification_area(area_id, area.name, area.wkt, area.enabled)
    if not success:
        raise HTTPException(status_code=404, detail="Notification area not found")

    return {"id": area_id, "name": area.name, "wkt": area.wkt, "enabled": area.enabled}


@router.delete("/api/notification-areas/{area_id}")
async def delete_notification_area(request: Request, area_id: int):
    """Delete a notification area."""
    db = get_db(request)
    success = await db.delete_notification_area(area_id)
    if not success:
        raise HTTPException(status_code=404, detail="Notification area not found")
    return {"deleted": True}


# ==================== Tickets API ====================

@router.get("/api/tickets")
async def list_tickets(request: Request):
    """
    List tickets within display cities.
    
    Query params:
    - city_ids: comma-separated list of display city IDs (optional)
    """
    db = get_db(request)
    config = get_config(request)

    # Parse city_ids query param
    city_ids_param = request.query_params.get("city_ids")
    
    if city_ids_param:
        city_ids = [int(x.strip()) for x in city_ids_param.split(",")]
        
        # Get city names for these IDs
        city_names = []
        for city_id in city_ids:
            city = await db.get_display_city(city_id)
            if city:
                city_names.append(city["name"])
        
        tickets = await db.get_tickets_in_cities(
            city_names=city_names,
            retention_days=config.tickets.retention_days,
        )
    else:
        # All enabled display cities
        cities = await db.get_display_cities(enabled_only=True)
        city_names = [city["name"] for city in cities]
        
        if city_names:
            tickets = await db.get_tickets_in_cities(
                city_names=city_names,
                retention_days=config.tickets.retention_days,
            )
        else:
            # No cities, return all recent tickets
            tickets = await db.get_all_tickets(retention_days=config.tickets.retention_days)

    # Format for frontend
    formatted = []
    for ticket in tickets:
        formatted.append({
            "ticket_number": ticket["ticket_number"],
            "ticket_type": ticket["ticket_type"],
            "status": ticket["status"],
            "call_date": ticket["call_date"],
            "released_at": ticket["released_at"],
            "county": ticket["county"],
            "city": ticket["city"],
            "address": ticket["address"],
            "cross_street": ticket["cross_street"],
            "latitude": ticket["latitude"],
            "longitude": ticket["longitude"],
            "bookmarked": bool(ticket["bookmarked"]),
            "raw_data": ticket.get("raw_data", {}),
        })

    return {"tickets": formatted}


@router.get("/api/tickets/{ticket_number}")
async def get_ticket_details(request: Request, ticket_number: str):
    """Get full details for a single ticket."""
    db = get_db(request)

    ticket = await db.get_ticket(ticket_number)
    if not ticket:
        raise HTTPException(status_code=404, detail="Ticket not found")

    raw_data = json.loads(ticket["raw_json"])

    return {
        "ticket_number": ticket["ticket_number"],
        "state_code": ticket["state_code"],
        "ticket_type": ticket["ticket_type"],
        "status": ticket["status"],
        "call_date": ticket["call_date"],
        "released_at": ticket["released_at"],
        "county": ticket["county"],
        "city": ticket["city"],
        "address": ticket["address"],
        "cross_street": ticket["cross_street"],
        "latitude": ticket["latitude"],
        "longitude": ticket["longitude"],
        "bookmarked": bool(ticket["bookmarked"]),
        "first_seen_at": ticket["first_seen_at"],
        "last_polled_at": ticket["last_polled_at"],
        "raw_data": raw_data,
    }


# ==================== Bookmarks API ====================

@router.post("/api/tickets/{ticket_number}/bookmark")
async def bookmark_ticket(request: Request, ticket_number: str):
    """Bookmark a ticket."""
    db = get_db(request)

    success = await db.bookmark_ticket(ticket_number)
    if not success:
        raise HTTPException(status_code=404, detail="Ticket not found")

    return {"bookmarked": True}


@router.delete("/api/tickets/{ticket_number}/bookmark")
async def unbookmark_ticket(request: Request, ticket_number: str):
    """Remove bookmark from a ticket."""
    db = get_db(request)

    success = await db.unbookmark_ticket(ticket_number)
    if not success:
        raise HTTPException(status_code=404, detail="Ticket not found")

    return {"bookmarked": False}


@router.get("/api/bookmarks")
async def list_bookmarks(request: Request):
    """List all bookmarked tickets."""
    db = get_db(request)
    tickets = await db.get_bookmarked_tickets()

    formatted = []
    for ticket in tickets:
        formatted.append({
            "ticket_number": ticket["ticket_number"],
            "ticket_type": ticket["ticket_type"],
            "status": ticket["status"],
            "city": ticket["city"],
            "county": ticket["county"],
            "address": ticket["address"],
            "released_at": ticket["released_at"],
            "bookmarked_at": ticket["bookmarked_at"],
        })

    return {"tickets": formatted}


# ==================== Config API (for frontend) ====================

@router.get("/api/config")
async def get_public_config(request: Request):
    """Get public config values needed by frontend."""
    config = get_config(request)

    return {
        "colors": {
            "normal": config.colors.normal,
            "emergency": config.colors.emergency,
            "damage": config.colors.damage,
            "pin_radius": config.colors.pin_radius,
        },
        "tickets": {
            "retention_days": config.tickets.retention_days,
            "age_slider_default": config.tickets.age_slider_default,
            "ticket_url_template": config.tickets.ticket_url_template,
            "map_embed_url_template": config.tickets.map_embed_url_template,
        },
    }


# ==================== Nearby Search (GPS proximity) ====================

@router.get("/nearby", response_class=HTMLResponse)
async def nearby(request: Request):
    """Nearby ticket search page - GPS-based proximity check."""
    config = get_config(request)

    return templates.TemplateResponse(
        "nearby.html",
        {
            "request": request,
            "config": config,
        },
    )


@router.get("/api/nearby/tickets")
async def nearby_tickets(
    request: Request,
    lat: float,
    lon: float,
    radius_ft: int = 1000,
    days_back: int = 14,
):
    """
    Search for tickets near a GPS coordinate.

    Queries the JULIE API with withinWkt (small circle polygon) and
    filters results client-side by haversine distance.
    """
    from shapely.geometry import Point
    from shapely.ops import transform as shapely_transform
    import math

    db = get_db(request)
    config = get_config(request)

    # Build a small circular WKT polygon around the point
    # Convert radius from feet to degrees (approximate)
    radius_deg = radius_ft / 364000.0  # ~1 degree ≈ 69 miles ≈ 364,000 ft

    # Generate circle vertices (32 points)
    import math
    coords = []
    for i in range(33):  # 33 to close the ring
        angle = 2 * math.pi * i / 32
        dlat = radius_deg * math.sin(angle)
        dlon = radius_deg * math.cos(angle) / math.cos(math.radians(lat))
        coords.append((lon + dlon, lat + dlat))

    wkt = f"POLYGON(({', '.join(f'{c[0]} {c[1]}' for c in coords)}))"

    # Search date range
    released_to = datetime.now()
    released_from = released_to - timedelta(days=days_back)

    # Use the API client to search
    client = request.app.state.client

    try:
        results = await client.search_tickets_with_split(
            released_from=released_from,
            released_to=released_to,
            within_wkt=wkt,
        )
    except Exception as e:
        return JSONResponse({"error": f"Search failed: {str(e)}"}, status_code=502)

    # Fetch details for each ticket and filter by distance
    radius_miles = radius_ft / 5280.0
    nearby_tickets = []

    for result in results:
        ticket_number = result.get("ticketNumber")
        if not ticket_number:
            continue

        # Check if already in DB (skip detail fetch)
        existing = await db.get_ticket(ticket_number)
        if existing and existing["latitude"] is not None:
            lat_t = existing["latitude"]
            lon_t = existing["longitude"]
        else:
            # Fetch details
            details = await client.get_ticket_details(ticket_number)
            if not details:
                continue

            from api_client import extract_coordinates_from_details, classify_ticket_type
            lat_t, lon_t = extract_coordinates_from_details(details)
            if lat_t is None:
                continue

        # Haversine distance
        dist = _haversine_miles(lat, lon, lat_t, lon_t)
        if dist <= radius_miles:
            nearby_tickets.append({
                "ticket_number": ticket_number,
                "distance_miles": round(dist, 3),
                "distance_ft": round(dist * 5280),
                "latitude": lat_t,
                "longitude": lon_t,
                "result": result,
            })

    # Sort by distance
    nearby_tickets.sort(key=lambda t: t["distance_miles"])

    return {
        "tickets": nearby_tickets,
        "center": {"lat": lat, "lon": lon},
        "radius_ft": radius_ft,
        "days_back": days_back,
        "total_found": len(nearby_tickets),
    }


def _haversine_miles(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Haversine distance in miles between two lat/lon points."""
    import math
    R = 3958.8  # Earth radius in miles
    dlat = math.radians(lat2 - lat1)
    dlon = math.radians(lon2 - lon1)
    a = (math.sin(dlat / 2) ** 2 +
         math.cos(math.radians(lat1)) * math.cos(math.radians(lat2)) *
         math.sin(dlon / 2) ** 2)
    c = 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))
    return R * c


# ==================== Manual Refresh ====================


@router.post("/api/refresh")
async def manual_refresh(request: Request):
    """Trigger a daily poll manually (requires at least one display city)."""
    db = get_db(request)
    poll_service = request.app.state.poll_service

    cities = await db.get_display_cities(enabled_only=True)
    if not cities:
        raise HTTPException(status_code=400, detail="No display cities configured. Add at least one city first.")

    logger.info("Manual refresh triggered via UI")
    result = await poll_service.run_daily_poll()
    return {"message": "Poll completed", "result": result}


# ==================== Notification Testing ====================

class TestNotificationRequest(BaseModel):
    area_id: Optional[int] = None  # Test one area, or all if omitted


@router.post("/api/notifications/test")
async def test_notifications(request: Request, body: TestNotificationRequest = None):
    """
    Test notification areas by checking all DB tickets against each area's polygon.

    Uses existing tickets in the database (not a fresh API search), so it works
    even when no new tickets have been filed. Useful for verifying that:
    - The WKT polygon is valid
    - Tickets exist inside the area
    - Email/Discord notifications fire correctly

    Optionally pass ``area_id`` to test a single area, or omit to test all enabled areas.
    """
    from shapely import wkt as shapely_wkt
    from shapely.geometry import Point
    from shapely.prepared import prep

    db = get_db(request)
    config = get_config(request)
    poll_service = request.app.state.poll_service

    # Get notification areas to test
    if body and body.area_id:
        area = await db.get_notification_area(body.area_id)
        if not area:
            raise HTTPException(status_code=404, detail="Notification area not found")
        areas_to_test = [area]
    else:
        areas_to_test = await db.get_notification_areas(enabled_only=True)

    if not areas_to_test:
        return {"message": "No notification areas configured", "results": []}

    # Build synthetic search results from ALL tickets in DB that have coordinates.
    # This ensures we check every cached ticket, not just city-scoped search results.
    all_tickets = await db.get_all_tickets(retention_days=90)
    synthetic_results = [
        {"ticketNumber": t["ticket_number"]}
        for t in all_tickets
        if t.get("latitude") is not None and t.get("longitude") is not None
    ]

    logger.info(
        f"Notification test: {len(synthetic_results)} tickets with coords, "
        f"{len(areas_to_test)} area(s) to test"
    )

    results = []

    for area in areas_to_test:
        area_id = area["id"]
        area_name = area["name"]
        area_wkt = area["wkt"]

        try:
            polygon = prep(shapely_wkt.loads(area_wkt))
        except Exception as e:
            results.append({
                "area_id": area_id,
                "area_name": area_name,
                "error": f"Invalid WKT: {e}",
            })
            continue

        # Find tickets inside this area
        matching_tickets = []
        new_matching_tickets = []

        for search_result in synthetic_results:
            ticket_num = search_result.get("ticketNumber")
            if not ticket_num:
                continue

            ticket = await db.get_ticket(ticket_num)
            if not ticket or ticket["latitude"] is None or ticket["longitude"] is None:
                continue

            point = Point(ticket["longitude"], ticket["latitude"])
            if polygon.contains(point):
                matching_tickets.append(ticket)

                already_notified = await db.has_ticket_been_notified(ticket_num, area_id)
                if not already_notified:
                    new_matching_tickets.append(ticket)

        # Send notifications for new matches
        notifications_sent = False
        if new_matching_tickets:
            await poll_service._send_notifications(area_id, area_name, new_matching_tickets)
            notifications_sent = True

        results.append({
            "area_id": area_id,
            "area_name": area_name,
            "total_tickets_checked": len(synthetic_results),
            "matching_tickets": len(matching_tickets),
            "new_unnotified": len(new_matching_tickets),
            "notifications_sent": notifications_sent,
            "sample_tickets": [
                {
                    "ticket_number": t["ticket_number"],
                    "city": t.get("city"),
                    "type": t.get("ticket_type"),
                    "status": t.get("status"),
                }
                for t in matching_tickets[:5]
            ],
        })

    return {
        "message": f"Tested {len(areas_to_test)} area(s) against {len(synthetic_results)} tickets",
        "results": results,
    }
