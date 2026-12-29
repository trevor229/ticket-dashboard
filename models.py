"""Database models and initialization for Ticket Dashboard."""

import aiosqlite
from pathlib import Path
from datetime import datetime


SCHEMA = """
-- Display cities (town/city names for map filtering)
CREATE TABLE IF NOT EXISTS display_cities (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE,
    enabled INTEGER DEFAULT 1,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- Notification areas (WKT polygons for email/Discord alerts)
CREATE TABLE IF NOT EXISTS notification_areas (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE,
    wkt TEXT NOT NULL,
    enabled INTEGER DEFAULT 1,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- Tickets (normalized fields + raw JSON)
CREATE TABLE IF NOT EXISTS tickets (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ticket_number TEXT NOT NULL UNIQUE,
    state_code TEXT NOT NULL,
    ticket_type TEXT NOT NULL,
    status TEXT NOT NULL,
    call_date TEXT,
    released_at TIMESTAMP,
    county TEXT,
    city TEXT,
    address TEXT,
    cross_street TEXT,
    latitude REAL,
    longitude REAL,
    raw_json TEXT NOT NULL,
    first_seen_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    last_polled_at TIMESTAMP,
    bookmarked INTEGER DEFAULT 0,
    bookmarked_at TIMESTAMP,
    notified_display_area_ids TEXT,  -- JSON array of area IDs that have notified this ticket
    notified_notification_area_ids TEXT  -- JSON array of notification area IDs
);

CREATE INDEX IF NOT EXISTS idx_tickets_released_at ON tickets(released_at);
CREATE INDEX IF NOT EXISTS idx_tickets_ticket_type ON tickets(ticket_type);
CREATE INDEX IF NOT EXISTS idx_tickets_status ON tickets(status);
CREATE INDEX IF NOT EXISTS idx_tickets_bookmarked ON tickets(bookmarked);

-- Poll runs audit log
CREATE TABLE IF NOT EXISTS poll_runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    poll_type TEXT NOT NULL,  -- 'daily' or 'hourly'
    started_at TIMESTAMP NOT NULL,
    completed_at TIMESTAMP,
    duration_seconds REAL,
    tickets_found INTEGER DEFAULT 0,
    tickets_new INTEGER DEFAULT 0,
    details_fetched INTEGER DEFAULT 0,
    errors TEXT,  -- JSON array of error messages
    status TEXT DEFAULT 'running'  -- 'running', 'completed', 'failed'
);

CREATE INDEX IF NOT EXISTS idx_poll_runs_started_at ON poll_runs(started_at);
CREATE INDEX IF NOT EXISTS idx_poll_runs_type ON poll_runs(poll_type);

-- Notifications sent log
CREATE TABLE IF NOT EXISTS notifications_sent (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    notification_area_id INTEGER NOT NULL,
    ticket_number TEXT NOT NULL,
    channel TEXT NOT NULL,  -- 'email' or 'discord'
    sent_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (notification_area_id) REFERENCES notification_areas(id)
);

CREATE INDEX IF NOT EXISTS idx_notifications_area ON notifications_sent(notification_area_id);
CREATE INDEX IF NOT EXISTS idx_notifications_ticket ON notifications_sent(ticket_number);
"""


async def init_database(db_path: str | Path) -> aiosqlite.Connection:
    """Initialize database connection and create tables."""
    path = Path(db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    
    db = await aiosqlite.connect(str(path))
    db.row_factory = aiosqlite.Row
    
    # Enable foreign keys
    await db.execute("PRAGMA foreign_keys = ON")
    
    # Create tables
    await db.executescript(SCHEMA)
    await db.commit()
    
    # Migration: display_areas -> display_cities (one-time, for existing DBs)
    cursor = await db.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name='display_areas'"
    )
    row = await cursor.fetchone()
    if row:
        # Old table exists; migrate city names into display_cities
        cursor = await db.execute("SELECT name, enabled FROM display_areas")
        old_areas = await cursor.fetchall()
        for area in old_areas:
            try:
                await db.execute(
                    "INSERT OR IGNORE INTO display_cities (name, enabled) VALUES (?, ?)",
                    (area["name"], area["enabled"]),
                )
            except Exception:
                pass  # Skip duplicates
        await db.commit()
    
    return db


async def get_connection(db_path: str | Path) -> aiosqlite.Connection:
    """Get existing database connection."""
    db = await aiosqlite.connect(str(db_path))
    db.row_factory = aiosqlite.Row
    await db.execute("PRAGMA foreign_keys = ON")
    return db
