"""Database operations for Ticket Dashboard."""

import aiosqlite
import json
from datetime import datetime, timedelta, timezone
from typing import Optional


def utcnow() -> datetime:
    """Timezone-aware UTC now (replaces deprecated datetime.utcnow)."""
    return datetime.now(timezone.utc)


def _parse_dt(value: str) -> datetime:
    """Parse an ISO timestamp; assume UTC if naive."""
    dt = datetime.fromisoformat(value)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


class Database:
    """Database operations wrapper."""
    
    def __init__(self, db: aiosqlite.Connection):
        self.db = db
    
    # ==================== Display Cities ====================
    
    async def create_display_city(self, name: str) -> int:
        """Create a new display city. Returns city ID."""
        cursor = await self.db.execute(
            "INSERT INTO display_cities (name) VALUES (?)",
            (name,),
        )
        await self.db.commit()
        return cursor.lastrowid
    
    async def get_display_cities(self, enabled_only: bool = False) -> list[dict]:
        """Get all display cities."""
        query = "SELECT * FROM display_cities"
        if enabled_only:
            query += " WHERE enabled = 1"
        query += " ORDER BY name"
        
        cursor = await self.db.execute(query)
        rows = await cursor.fetchall()
        return [dict(row) for row in rows]
    
    async def get_display_city(self, city_id: int) -> dict | None:
        """Get a single display city by ID."""
        cursor = await self.db.execute(
            "SELECT * FROM display_cities WHERE id = ?", (city_id,)
        )
        row = await cursor.fetchone()
        return dict(row) if row else None
    
    async def update_display_city(self, city_id: int, name: str, enabled: bool) -> bool:
        """Update a display city."""
        cursor = await self.db.execute(
            """UPDATE display_cities 
               SET name = ?, enabled = ?, updated_at = CURRENT_TIMESTAMP 
               WHERE id = ?""",
            (name, int(enabled), city_id),
        )
        await self.db.commit()
        return cursor.rowcount > 0
    
    async def delete_display_city(self, city_id: int) -> bool:
        """Delete a display city."""
        cursor = await self.db.execute(
            "DELETE FROM display_cities WHERE id = ?", (city_id,)
        )
        await self.db.commit()
        return cursor.rowcount > 0
    
    # ==================== Notification Areas ====================
    
    async def create_notification_area(self, name: str, wkt: str) -> int:
        """Create a new notification area. Returns area ID."""
        cursor = await self.db.execute(
            "INSERT INTO notification_areas (name, wkt) VALUES (?, ?)",
            (name, wkt),
        )
        await self.db.commit()
        return cursor.lastrowid
    
    async def get_notification_areas(self, enabled_only: bool = False) -> list[dict]:
        """Get all notification areas."""
        query = "SELECT * FROM notification_areas"
        if enabled_only:
            query += " WHERE enabled = 1"
        query += " ORDER BY name"
        
        cursor = await self.db.execute(query)
        rows = await cursor.fetchall()
        return [dict(row) for row in rows]
    
    async def get_notification_area(self, area_id: int) -> dict | None:
        """Get a single notification area by ID."""
        cursor = await self.db.execute(
            "SELECT * FROM notification_areas WHERE id = ?", (area_id,)
        )
        row = await cursor.fetchone()
        return dict(row) if row else None
    
    async def update_notification_area(self, area_id: int, name: str, wkt: str, enabled: bool) -> bool:
        """Update a notification area."""
        cursor = await self.db.execute(
            """UPDATE notification_areas 
               SET name = ?, wkt = ?, enabled = ?, updated_at = CURRENT_TIMESTAMP 
               WHERE id = ?""",
            (name, wkt, int(enabled), area_id),
        )
        await self.db.commit()
        return cursor.rowcount > 0
    
    async def delete_notification_area(self, area_id: int) -> bool:
        """Delete a notification area and clean up references."""
        # Clear from notifications_sent
        await self.db.execute(
            "DELETE FROM notifications_sent WHERE notification_area_id = ?", (area_id,)
        )
        # Remove area_id from tickets' notified_notification_area_ids JSON arrays
        rows = await self.db.execute_fetchall(
            "SELECT ticket_number, notified_notification_area_ids FROM tickets "
            "WHERE notified_notification_area_ids IS NOT NULL AND notified_notification_area_ids != '[]'"
        )
        for row in rows:
            ticket_num = row[0]
            ids_json = row[1]
            try:
                import json
                area_ids = json.loads(ids_json)
                if area_id in area_ids:
                    area_ids.remove(area_id)
                    await self.db.execute(
                        "UPDATE tickets SET notified_notification_area_ids = ? WHERE ticket_number = ?",
                        (json.dumps(area_ids), ticket_num),
                    )
            except (json.JSONDecodeError, TypeError):
                pass
        # Delete the area itself
        cursor = await self.db.execute(
            "DELETE FROM notification_areas WHERE id = ?", (area_id,)
        )
        await self.db.commit()
        return cursor.rowcount > 0
    
    # ==================== Tickets ====================
    
    async def upsert_ticket(
        self,
        ticket_number: str,
        state_code: str,
        ticket_type: str,
        status: str,
        call_date: str | None,
        released_at: datetime | None,
        county: str | None,
        city: str | None,
        address: str | None,
        cross_street: str | None,
        latitude: float | None,
        longitude: float | None,
        raw_json: dict,
    ) -> bool:
        """Insert or update a ticket. Returns True if new, False if updated."""
        released_at_str = released_at.isoformat() if released_at else None
        raw_json_str = json.dumps(raw_json)
        
        cursor = await self.db.execute(
            "SELECT id FROM tickets WHERE ticket_number = ?", (ticket_number,)
        )
        existing = await cursor.fetchone()
        
        if existing:
            # Update existing
            await self.db.execute(
                """UPDATE tickets 
                   SET ticket_type = ?, status = ?, call_date = ?, released_at = ?,
                       county = ?, city = ?, address = ?, cross_street = ?,
                       latitude = ?, longitude = ?, raw_json = ?, last_polled_at = CURRENT_TIMESTAMP
                   WHERE ticket_number = ?""",
                (
                    ticket_type, status, call_date, released_at_str,
                    county, city, address, cross_street,
                    latitude, longitude, raw_json_str, ticket_number,
                ),
            )
            await self.db.commit()
            return False
        else:
            # Insert new
            await self.db.execute(
                """INSERT INTO tickets 
                   (ticket_number, state_code, ticket_type, status, call_date, released_at,
                    county, city, address, cross_street, latitude, longitude, raw_json)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    ticket_number, state_code, ticket_type, status, call_date, released_at_str,
                    county, city, address, cross_street, latitude, longitude, raw_json_str,
                ),
            )
            await self.db.commit()
            return True
    
    async def get_ticket(self, ticket_number: str) -> dict | None:
        """Get a single ticket by number."""
        cursor = await self.db.execute(
            "SELECT * FROM tickets WHERE ticket_number = ?", (ticket_number,)
        )
        row = await cursor.fetchone()
        return dict(row) if row else None
    
    async def get_tickets_in_cities(
        self,
        city_names: list[str],
        retention_days: int = 7,
        include_bookmarked: bool = True,
    ) -> list[dict]:
        """
        Get all tickets in any of the given cities.
        
        Filters by retention window unless bookmarked.
        Case-insensitive match on city names.
        """
        cutoff = utcnow() - timedelta(days=retention_days)
        cutoff_str = cutoff.isoformat()
        
        # Build placeholders for IN clause (case-insensitive via UPPER())
        placeholders = ",".join("?" * len(city_names))
        
        query = f"""
            SELECT * FROM tickets 
            WHERE (released_at >= ? OR bookmarked = 1)
              AND latitude IS NOT NULL 
              AND longitude IS NOT NULL
              AND UPPER(city) IN ({placeholders})
            ORDER BY released_at DESC
        """
        
        cursor = await self.db.execute(query, (cutoff_str, *[name.upper() for name in city_names]))
        rows = await cursor.fetchall()
        
        tickets = []
        for row in rows:
            ticket = dict(row)
            ticket["raw_data"] = json.loads(ticket["raw_json"])
            tickets.append(ticket)
        
        return tickets
    
    async def get_all_tickets(
        self,
        retention_days: int = 7,
        include_bookmarked: bool = True,
    ) -> list[dict]:
        """Get all tickets (for manual refresh without area filtering)."""
        cutoff = utcnow() - timedelta(days=retention_days)
        cutoff_str = cutoff.isoformat()
        
        query = """
            SELECT * FROM tickets 
            WHERE (released_at >= ? OR bookmarked = 1)
              AND latitude IS NOT NULL 
              AND longitude IS NOT NULL
            ORDER BY released_at DESC
        """
        
        cursor = await self.db.execute(query, (cutoff_str,))
        rows = await cursor.fetchall()
        
        tickets = []
        for row in rows:
            ticket = dict(row)
            ticket["raw_data"] = json.loads(ticket["raw_json"])
            tickets.append(ticket)
        
        return tickets
    
    async def bookmark_ticket(self, ticket_number: str) -> bool:
        """Bookmark a ticket."""
        cursor = await self.db.execute(
            """UPDATE tickets 
               SET bookmarked = 1, bookmarked_at = CURRENT_TIMESTAMP 
               WHERE ticket_number = ?""",
            (ticket_number,),
        )
        await self.db.commit()
        return cursor.rowcount > 0
    
    async def unbookmark_ticket(self, ticket_number: str) -> bool:
        """Remove bookmark from a ticket."""
        cursor = await self.db.execute(
            """UPDATE tickets 
               SET bookmarked = 0, bookmarked_at = NULL 
               WHERE ticket_number = ?""",
            (ticket_number,),
        )
        await self.db.commit()
        return cursor.rowcount > 0
    
    async def get_bookmarked_tickets(self) -> list[dict]:
        """Get all bookmarked tickets."""
        cursor = await self.db.execute(
            """SELECT * FROM tickets 
               WHERE bookmarked = 1 
               ORDER BY bookmarked_at DESC"""
        )
        rows = await cursor.fetchall()
        
        tickets = []
        for row in rows:
            ticket = dict(row)
            ticket["raw_data"] = json.loads(ticket["raw_json"])
            tickets.append(ticket)
        
        return tickets
    
    async def mark_ticket_notified(
        self,
        ticket_number: str,
        notification_area_id: int,
        channel: str,
    ) -> None:
        """Mark a ticket as notified for a specific area and channel."""
        # Update the JSON array in tickets table
        cursor = await self.db.execute(
            "SELECT notified_notification_area_ids FROM tickets WHERE ticket_number = ?",
            (ticket_number,),
        )
        row = await cursor.fetchone()
        
        if row:
            current = row["notified_notification_area_ids"]
            area_ids = json.loads(current) if current else []
            
            if notification_area_id not in area_ids:
                area_ids.append(notification_area_id)
                await self.db.execute(
                    "UPDATE tickets SET notified_notification_area_ids = ? WHERE ticket_number = ?",
                    (json.dumps(area_ids), ticket_number),
                )
        
        # Log the notification
        await self.db.execute(
            """INSERT INTO notifications_sent (notification_area_id, ticket_number, channel)
               VALUES (?, ?, ?)""",
            (notification_area_id, ticket_number, channel),
        )
        
        await self.db.commit()
    
    async def has_ticket_been_notified(
        self,
        ticket_number: str,
        notification_area_id: int,
    ) -> bool:
        """Check if a ticket was already notified for a specific area."""
        cursor = await self.db.execute(
            "SELECT notified_notification_area_ids FROM tickets WHERE ticket_number = ?",
            (ticket_number,),
        )
        row = await cursor.fetchone()
        
        if not row:
            return False
        
        current = row["notified_notification_area_ids"]
        area_ids = json.loads(current) if current else []
        
        return notification_area_id in area_ids
    
    async def cleanup_old_tickets(self, retention_days: int) -> int:
        """Delete tickets older than retention_days (unless bookmarked). Returns count deleted."""
        # Add 1-day buffer so tickets at the edge of the search window
        # aren't immediately deleted after being inserted by the same poll.
        cutoff = utcnow() - timedelta(days=retention_days + 1)
        cutoff_str = cutoff.isoformat()
        
        cursor = await self.db.execute(
            """DELETE FROM tickets 
               WHERE released_at < ? AND bookmarked = 0""",
            (cutoff_str,),
        )
        await self.db.commit()
        return cursor.rowcount
    
    # ==================== Poll Runs ====================
    
    async def start_poll_run(self, poll_type: str) -> int:
        """Start a new poll run. Returns poll_run ID."""
        cursor = await self.db.execute(
            "INSERT INTO poll_runs (poll_type, started_at, status) VALUES (?, ?, ?)",
            (poll_type, utcnow().isoformat(), "running"),
        )
        await self.db.commit()
        return cursor.lastrowid
    
    async def complete_poll_run(
        self,
        poll_run_id: int,
        tickets_found: int,
        tickets_new: int,
        details_fetched: int,
        errors: list[str] | None = None,
    ) -> None:
        """Mark a poll run as completed."""
        now = utcnow()
        
        cursor = await self.db.execute(
            "SELECT started_at FROM poll_runs WHERE id = ?", (poll_run_id,)
        )
        row = await cursor.fetchone()
        duration = None
        
        if row:
            started = _parse_dt(row["started_at"])
            duration = (now - started).total_seconds()
        
        errors_json = json.dumps(errors) if errors else None
        
        await self.db.execute(
            """UPDATE poll_runs 
               SET completed_at = ?, duration_seconds = ?, tickets_found = ?,
                   tickets_new = ?, details_fetched = ?, errors = ?, status = ?
               WHERE id = ?""",
            (
                now.isoformat(), duration, tickets_found,
                tickets_new, details_fetched, errors_json, "completed", poll_run_id,
            ),
        )
        await self.db.commit()
    
    async def fail_poll_run(self, poll_run_id: int, error_message: str) -> None:
        """Mark a poll run as failed."""
        now = utcnow()
        
        cursor = await self.db.execute(
            "SELECT started_at FROM poll_runs WHERE id = ?", (poll_run_id,)
        )
        row = await cursor.fetchone()
        duration = None
        
        if row:
            started = _parse_dt(row["started_at"])
            duration = (now - started).total_seconds()
        
        await self.db.execute(
            """UPDATE poll_runs 
               SET completed_at = ?, duration_seconds = ?, errors = ?, status = ?
               WHERE id = ?""",
            (now.isoformat(), duration, json.dumps([error_message]), "failed", poll_run_id),
        )
        await self.db.commit()
    
    async def get_recent_poll_runs(self, limit: int = 10) -> list[dict]:
        """Get recent poll runs for health page."""
        cursor = await self.db.execute(
            """SELECT * FROM poll_runs 
               ORDER BY started_at DESC 
               LIMIT ?""",
            (limit,),
        )
        rows = await cursor.fetchall()
        return [dict(row) for row in rows]
    
    async def get_stats(self) -> dict:
        """Get database statistics for health page."""
        stats = {}
        
        # Ticket counts
        cursor = await self.db.execute("SELECT COUNT(*) as count FROM tickets")
        row = await cursor.fetchone()
        stats["total_tickets"] = row["count"]
        
        cursor = await self.db.execute("SELECT COUNT(*) as count FROM tickets WHERE bookmarked = 1")
        row = await cursor.fetchone()
        stats["bookmarked_tickets"] = row["count"]
        
        # City counts
        cursor = await self.db.execute("SELECT COUNT(*) as count FROM display_cities")
        row = await cursor.fetchone()
        stats["display_cities"] = row["count"]
        
        cursor = await self.db.execute("SELECT COUNT(*) as count FROM notification_areas")
        row = await cursor.fetchone()
        stats["notification_areas"] = row["count"]
        
        # Recent poll runs
        stats["recent_poll_runs"] = await self.get_recent_poll_runs(limit=5)
        
        return stats
