"""Basic smoke tests for Ticket Dashboard."""

import pytest
import tempfile
import os
from pathlib import Path
from datetime import datetime, timezone


def utcnow():
    """Timezone-aware UTC now (replaces deprecated datetime.utcnow)."""
    return datetime.now(timezone.utc)

# Add project root to path
import sys
sys.path.insert(0, str(Path(__file__).parent.parent))


@pytest.fixture
def temp_db():
    """Create a temporary database for testing."""
    from models import init_database

    with tempfile.TemporaryDirectory() as tmpdir:
        db_path = Path(tmpdir) / "test.db"
        yield db_path


@pytest.fixture
async def database(temp_db):
    """Initialize database and return Database wrapper."""
    from models import init_database
    from db_operations import Database

    db = await init_database(temp_db)
    yield Database(db)
    # Close connection so Windows can delete the temp DB file
    await db.close()


# ==================== Config Tests ====================

def test_load_config_defaults():
    """Test config loader with no file (defaults)."""
    from config_loader import load_config

    config = load_config("nonexistent.yaml")

    assert config.api.base_url == "https://julie.iprism.occinc.com"
    assert config.api.state == "IL"
    assert config.polling.poll_days_back == 7
    assert config.tickets.retention_days == 7
    assert config.colors.normal == "#3B82F6"


def test_load_config_from_file():
    """Test config loader with actual config file."""
    from config_loader import load_config

    config_path = Path(__file__).parent.parent / "config.yaml"
    if not config_path.exists():
        pytest.skip("config.yaml not found")

    config = load_config(config_path)

    assert config.api.state == "IL"
    assert config.polling.daily_poll_cron == "0 6 * * *"


# ==================== API Client Tests ====================

def test_classify_ticket_type():
    """Test ticket type classification."""
    from api_client import classify_ticket_type

    assert classify_ticket_type("NORMAL") == "normal"
    assert classify_ticket_type("EMERGENCY_SHORT_NOTICE") == "emergency"
    assert classify_ticket_type("EMERGENCY - SHORT") == "emergency"
    assert classify_ticket_type("DAMAGE") == "damage"
    assert classify_ticket_type("EXPOSED") == "damage"


def test_extract_coordinates():
    """Test coordinate extraction from details."""
    from api_client import extract_coordinates_from_details

    # Test exactly one digSiteCircleCentres -> those coordinates
    details = {
        "digSiteCircleCentres": [
            {"latitude": 41.6, "longitude": -88.3},
        ]
    }
    lat, lon = extract_coordinates_from_details(details)
    assert lat == 41.6
    assert lon == -88.3

    # Test multiple circle centres -> fall through to shapes
    details = {
        "digSiteCircleCentres": [
            {"latitude": 41.6, "longitude": -88.3},
            {"latitude": 41.7, "longitude": -88.4},
        ]
    }
    lat, lon = extract_coordinates_from_details(details)
    assert lat is None  # no shapes, no locationOfWork

    # Test digSiteShapes -> area-weighted centroid of a square
    details = {
        "digSiteShapes": [
            {
                "outline": [
                    {"latitude": 41.0, "longitude": -88.0},
                    {"latitude": 41.0, "longitude": -87.0},
                    {"latitude": 42.0, "longitude": -87.0},
                    {"latitude": 42.0, "longitude": -88.0},
                ],
                "holes": [],
            }
        ]
    }
    lat, lon = extract_coordinates_from_details(details)
    assert abs(lat - 41.5) < 1e-9
    assert abs(lon - -87.5) < 1e-9

    # Test locationOfWork fallback
    details = {
        "locationOfWork": "CENTERPOINT COORDINATES: LAT:41.7 LON:-88.4"
    }
    lat, lon = extract_coordinates_from_details(details)
    assert lat == 41.7
    assert lon == -88.4


# ==================== Database Tests ====================

@pytest.mark.asyncio
async def test_display_cities_crud(database):
    """Test display city CRUD operations."""
    # Create
    city_id = await database.create_display_city("Frankfort")
    assert city_id is not None

    # Read
    cities = await database.get_display_cities()
    assert len(cities) == 1
    assert cities[0]["name"] == "Frankfort"

    # Update
    success = await database.update_display_city(city_id, "Mokena", False)
    assert success

    cities = await database.get_display_cities()
    assert cities[0]["name"] == "Mokena"
    assert cities[0]["enabled"] == 0

    # Delete
    success = await database.delete_display_city(city_id)
    assert success

    cities = await database.get_display_cities()
    assert len(cities) == 0


@pytest.mark.asyncio
async def test_ticket_upsert_and_bookmark(database):
    """Test ticket upsert and bookmark operations."""
    released_at = utcnow()

    # Insert new ticket
    is_new = await database.upsert_ticket(
        ticket_number="1234567890",
        state_code="IL",
        ticket_type="normal",
        status="Active",
        call_date="2026-12-15",
        released_at=released_at,
        county="COOK",
        city="CHICAGO",
        address="123 MAIN ST",
        cross_street=None,
        latitude=41.8,
        longitude=-87.6,
        raw_json={"ticketNumber": "1234567890"},
    )
    assert is_new

    # Upsert again (should update, not insert)
    is_new = await database.upsert_ticket(
        ticket_number="1234567890",
        state_code="IL",
        ticket_type="normal",
        status="Completed",
        call_date="2026-12-15",
        released_at=released_at,
        county="COOK",
        city="CHICAGO",
        address="123 MAIN ST",
        cross_street=None,
        latitude=41.8,
        longitude=-87.6,
        raw_json={"ticketNumber": "1234567890"},
    )
    assert not is_new

    # Get ticket
    ticket = await database.get_ticket("1234567890")
    assert ticket is not None
    assert ticket["status"] == "Completed"

    # Bookmark
    success = await database.bookmark_ticket("1234567890")
    assert success

    ticket = await database.get_ticket("1234567890")
    assert ticket["bookmarked"] == 1

    # Unbookmark
    success = await database.unbookmark_ticket("1234567890")
    assert success

    ticket = await database.get_ticket("1234567890")
    assert ticket["bookmarked"] == 0


@pytest.mark.asyncio
async def test_notification_deduplication(database):
    """Test notification deduplication tracking."""
    # Insert a ticket
    await database.upsert_ticket(
        ticket_number="9876543210",
        state_code="IL",
        ticket_type="normal",
        status="Active",
        call_date="2026-12-15",
        released_at=utcnow(),
        county="DUPAGE",
        city="NAPERVILLE",
        address="456 OAK DR",
        cross_street=None,
        latitude=41.7,
        longitude=-88.1,
        raw_json={"ticketNumber": "9876543210"},
    )

    # Create notification area
    area_id = await database.create_notification_area("Test Notify", "POLYGON((-89 41, -87 41, -87 42, -89 42, -89 41))")

    # Check not notified yet
    notified = await database.has_ticket_been_notified("9876543210", area_id)
    assert not notified

    # Mark as notified
    await database.mark_ticket_notified("9876543210", area_id, "email")

    # Check now notified
    notified = await database.has_ticket_been_notified("9876543210", area_id)
    assert notified


@pytest.mark.asyncio
async def test_poll_runs(database):
    """Test poll run audit logging."""
    # Start a poll
    poll_id = await database.start_poll_run("daily")
    assert poll_id is not None

    # Complete it
    await database.complete_poll_run(
        poll_run_id=poll_id,
        tickets_found=42,
        tickets_new=5,
        details_fetched=5,
        errors=None,
    )

    # Get recent runs
    runs = await database.get_recent_poll_runs(limit=10)
    assert len(runs) == 1
    assert runs[0]["status"] == "completed"
    assert runs[0]["tickets_found"] == 42


# ==================== Stats Tests ====================

@pytest.mark.asyncio
async def test_stats(database):
    """Test database statistics."""
    # Insert some data
    await database.create_display_city("Frankfort")
    await database.create_notification_area("Notify 1", "POLYGON((-89 41, -88 41, -88 42, -89 42, -89 41))")

    await database.upsert_ticket(
        ticket_number="1111111111",
        state_code="IL",
        ticket_type="normal",
        status="Active",
        call_date="2026-12-15",
        released_at=utcnow(),
        county="COOK",
        city="CHICAGO",
        address="1 MAIN",
        cross_street=None,
        latitude=41.8,
        longitude=-87.6,
        raw_json={},
    )

    await database.bookmark_ticket("1111111111")

    stats = await database.get_stats()

    assert stats["total_tickets"] == 1
    assert stats["bookmarked_tickets"] == 1
    assert stats["display_cities"] == 1
    assert stats["notification_areas"] == 1


# ==================== Notification Tests ====================

def test_email_html_builder():
    """Test email HTML generation."""
    from notifications import EmailNotifier

    notifier = EmailNotifier(
        smtp_host="smtp.gmail.com",
        smtp_port=587,
        username="test@gmail.com",
        password="password",
        recipient="recipient@example.com",
    )

    tickets = [
        {
            "ticket_number": "1234567890",
            "ticket_type": "normal",
            "status": "Active",
            "address": "123 MAIN ST",
            "city": "CHICAGO",
            "county": "COOK",
            "released_at": utcnow().isoformat(),
        }
    ]

    html = notifier.build_email_html(tickets, "Test Area")

    assert "1234567890" in html
    assert "Test Area" in html
    assert "CHICAGO" in html


def test_discord_embed_builder():
    """Test Discord embed generation."""
    from notifications import DiscordNotifier

    notifier = DiscordNotifier(webhook_url="https://discord.com/api/webhooks/test")

    tickets = [
        {
            "ticket_number": "1234567890",
            "ticket_type": "emergency",
            "status": "Active",
            "address": "456 ELM ST",
            "city": "JOLIET",
            "released_at": utcnow().isoformat(),
        }
    ]

    embed = notifier.build_embed(tickets, "Test Area")

    assert "Test Area" in embed["title"]
    assert len(embed["fields"]) == 1
    assert "1234567890" in embed["fields"][0]["name"]
