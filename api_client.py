"""JULIE/iPrism API client for Ticket Dashboard."""

import httpx
import asyncio
import json
from datetime import datetime, timedelta
from typing import Optional
from urllib.parse import urlencode


class JULIEClient:
    """Async client for the JULIE/iPrism public API."""
    
    def __init__(
        self,
        base_url: str,
        state: str = "IL",
        request_delay: float = 0.5,
        max_retries: int = 3,
        retry_backoff_base: int = 2,
    ):
        self.base_url = base_url.rstrip("/")
        self.state = state
        self.request_delay = request_delay
        self.max_retries = max_retries
        self.retry_backoff_base = retry_backoff_base
        self._client: Optional[httpx.AsyncClient] = None
    
    async def __aenter__(self):
        self._client = httpx.AsyncClient(
            base_url=self.base_url,
            timeout=30.0,
            headers={"Accept": "application/json"},
        )
        return self
    
    async def __aexit__(self, exc_type, exc_val, exc_tb):
        if self._client:
            await self._client.aclose()
    
    @property
    def client(self) -> httpx.AsyncClient:
        if not self._client:
            raise RuntimeError("Client not initialized. Use async context manager.")
        return self._client
    
    async def _request_with_retry(
        self,
        method: str,
        path: str,
        params: dict | None = None,
        **kwargs,
    ) -> httpx.Response:
        """Make HTTP request with exponential backoff retry."""
        last_error = None
        
        for attempt in range(self.max_retries):
            try:
                response = await self.client.request(method, path, params=params, **kwargs)
                
                if response.status_code == 200:
                    return response
                
                # Retry on 429 or 5xx
                if response.status_code == 429 or response.status_code >= 500:
                    last_error = f"HTTP {response.status_code}: {response.text[:200]}"
                    backoff = self.retry_backoff_base ** attempt
                    await asyncio.sleep(backoff)
                    continue
                
                # Non-retryable error
                response.raise_for_status()
                
            except httpx.RequestError as e:
                last_error = str(e)
                backoff = self.retry_backoff_base ** attempt
                await asyncio.sleep(backoff)
        
        raise RuntimeError(f"Request failed after {self.max_retries} retries: {last_error}")
    
    async def search_tickets(
        self,
        released_from: datetime | None = None,
        released_to: datetime | None = None,
        ticket_type: str | None = None,
        within_wkt: str | None = None,
        county: str | None = None,
        city: str | None = None,
    ) -> dict:
        """
        Search tickets via /v1/public/ticket-search.
        
        Returns: {"results": [...], "truncated": bool, "limit": int}
        """
        params = {"state": self.state}
        
        if released_from:
            params["releasedFrom"] = released_from.strftime("%Y-%m-%d")
        if released_to:
            params["releasedTo"] = released_to.strftime("%Y-%m-%d")
        if ticket_type:
            params["ticketType"] = ticket_type
        if within_wkt:
            params["withinWkt"] = within_wkt
        if county:
            params["county"] = county
        if city:
            params["city"] = city
        
        response = await self._request_with_retry("GET", "/v1/public/ticket-search", params=params)
        return response.json()
    
    async def search_tickets_with_split(
        self,
        released_from: datetime,
        released_to: datetime,
        ticket_type: str | None = None,
        within_wkt: str | None = None,
        city: str | None = None,
        max_results: int = 1000,
    ) -> list[dict]:
        """
        Search tickets, splitting by date range if truncated.
        
        Recursively splits the date window in half until under max_results.
        """
        result = await self.search_tickets(
            released_from=released_from,
            released_to=released_to,
            ticket_type=ticket_type,
            within_wkt=within_wkt,
            city=city,
        )
        
        results = result.get("results", [])
        truncated = result.get("truncated", False)
        
        if not truncated or len(results) < max_results:
            return results
        
        # Split date range in half and recurse
        total_days = (released_to - released_from).days
        if total_days <= 1:
            # Can't split further, return what we have
            return results
        
        mid_date = released_from + timedelta(days=total_days // 2)
        
        # Search first half
        first_half = await self.search_tickets_with_split(
            released_from=released_from,
            released_to=mid_date,
            ticket_type=ticket_type,
            within_wkt=within_wkt,
            city=city,
            max_results=max_results,
        )
        
        # Small delay between split searches
        await asyncio.sleep(self.request_delay)
        
        # Search second half
        second_half = await self.search_tickets_with_split(
            released_from=mid_date,
            released_to=released_to,
            ticket_type=ticket_type,
            within_wkt=within_wkt,
            city=city,
            max_results=max_results,
        )
        
        # Merge and deduplicate by ticket number
        seen = set()
        merged = []
        for ticket in first_half + second_half:
            num = ticket.get("ticketNumber")
            if num and num not in seen:
                seen.add(num)
                merged.append(ticket)
        
        return merged
    
    async def get_ticket_details(self, ticket_number: str) -> dict | None:
        """
        Fetch full ticket details via /v1/public/tickets/{state}/{ticketNumber}.
        
        Returns the full ticket JSON or None on failure.
        """
        path = f"/v1/public/tickets/{self.state}/{ticket_number}"
        
        try:
            response = await self._request_with_retry("GET", path)
            return response.json()
        except RuntimeError:
            return None
    
    async def get_ticket_details_batch(
        self,
        ticket_numbers: list[str],
        delay: float | None = None,
    ) -> dict[str, dict]:
        """
        Fetch details for multiple tickets sequentially with delay.
        
        Returns: {ticket_number: ticket_json}
        """
        if delay is None:
            delay = self.request_delay
        
        results = {}
        
        for i, ticket_num in enumerate(ticket_numbers):
            details = await self.get_ticket_details(ticket_num)
            if details:
                results[ticket_num] = details
            
            # Delay between requests (except after last)
            if i < len(ticket_numbers) - 1:
                await asyncio.sleep(delay)
        
        return results
    
    async def get_search_options(self) -> dict:
        """
        Fetch ticket search options via /v1/public/ticket-search/options?state=IL.
        
        Returns available ticket types and search configuration.
        """
        params = {"state": self.state}
        response = await self._request_with_retry("GET", "/v1/public/ticket-search/options", params=params)
        return response.json()


def _shape_to_polygon(shape: dict):
    """
    Convert a digSiteShapes entry to a Shapely Polygon.
    
    Shape format: {"outline": [{"latitude": lat, "longitude": lon}, ...],
                   "holes": [[{"latitude", "longitude"}, ...], ...]}
    Returns None if the outline has fewer than 3 vertices or is malformed.
    """
    from shapely.geometry import Polygon

    outline = shape.get("outline") or []
    coords = [
        (p["longitude"], p["latitude"])
        for p in outline
        if p.get("latitude") is not None and p.get("longitude") is not None
    ]
    if len(coords) < 3:
        return None

    holes = []
    for hole in shape.get("holes") or []:
        hole_coords = [
            (p["longitude"], p["latitude"])
            for p in hole
            if p.get("latitude") is not None and p.get("longitude") is not None
        ]
        if len(hole_coords) >= 3:
            holes.append(hole_coords)

    try:
        return Polygon(coords, holes)
    except Exception:
        return None


def _centroid_from_shapes(shapes: list[dict]):
    """
    Compute the area-weighted geometric centroid of a list of digSiteShapes.
    
    Returns (lat, lon) or None if no usable geometry exists.
    If the centroid falls outside the geometry (e.g. concave shapes),
    snaps to a point guaranteed to be on the surface via representative_point().
    """
    from shapely.ops import unary_union

    polygons = [poly for poly in (_shape_to_polygon(s) for s in shapes) if poly is not None]
    if not polygons:
        return None

    geom = unary_union(polygons)
    point = geom.centroid

    if not geom.contains(point):
        point = geom.representative_point()

    return (float(point.y), float(point.x))


def extract_coordinates_from_details(details: dict) -> tuple[float | None, float | None]:
    """
    Extract latitude/longitude from ticket details for pin placement.
    
    Priority:
    1. Exactly one digSiteCircleCentres entry -> use those coordinates.
       (Multiple circles are ambiguous; fall through to shapes.)
    2. One or more digSiteShapes -> area-weighted geometric centroid;
       snapped to the surface if the centroid falls outside the geometry.
    3. Fallback: parse locationOfWork text for LAT:/LON:.
    """
    # 1. Exactly one circle centre
    circle_centers = details.get("digSiteCircleCentres") or []
    if len(circle_centers) == 1:
        center = circle_centers[0]
        lat = center.get("latitude")
        lon = center.get("longitude")
        if lat is not None and lon is not None:
            return (float(lat), float(lon))
    
    # 2. Dig site shapes - area-weighted centroid
    dig_site_shapes = details.get("digSiteShapes") or []
    if dig_site_shapes:
        result = _centroid_from_shapes(dig_site_shapes)
        if result is not None:
            return result
    
    # 3. Fallback: parse from locationOfWork text
    location_text = details.get("locationOfWork", "")
    if "LAT:" in location_text and "LON:" in location_text:
        import re
        lat_match = re.search(r"LAT:\s*([-\d.]+)", location_text)
        lon_match = re.search(r"LON:\s*([-\d.]+)", location_text)
        if lat_match and lon_match:
            try:
                return (float(lat_match.group(1)), float(lon_match.group(1)))
            except ValueError:
                pass
    
    return (None, None)


def classify_ticket_type(raw_type: str) -> str:
    """
    Classify a raw ticket type into one of three categories.
    
    Returns: 'normal', 'emergency', or 'damage'
    """
    upper = raw_type.upper()
    
    if "EMERGENCY" in upper:
        return "emergency"
    elif "DAMAGE" in upper or "EXPOSED" in upper:
        return "damage"
    else:
        return "normal"
