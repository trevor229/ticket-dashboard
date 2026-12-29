"""APScheduler setup and poll logic for Ticket Dashboard."""

import json
import logging
from datetime import datetime, timedelta, timezone
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger

from api_client import JULIEClient, extract_coordinates_from_details, classify_ticket_type
from db_operations import Database
from notifications import EmailNotifier, DiscordNotifier
from config_loader import Config

logger = logging.getLogger(__name__)


def utcnow() -> datetime:
    """Timezone-aware UTC now (replaces deprecated datetime.utcnow)."""
    return datetime.now(timezone.utc)


def _parse_dt(value: str) -> datetime:
    """Parse an ISO timestamp; assume UTC if naive."""
    dt = datetime.fromisoformat(value)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


class PollService:
    """Encapsulates poll logic (daily and hourly)."""

    def __init__(
        self,
        config: Config,
        database: Database,
        client: JULIEClient,
    ):
        self.config = config
        self.db = database
        self.client = client
        self._poll_lock = False  # Simple lock to prevent concurrent polls

    async def run_daily_poll(self):
        """
        Daily poll: fetch all tickets within display cities.
        
        - Searches all ticket types
        - Fetches details for new tickets
        - Checks notification areas and sends alerts for new matches
        """
        if self._poll_lock:
            logger.info("Daily poll skipped (already running)")
            return

        self._poll_lock = True
        poll_run_id = await self.db.start_poll_run("daily")
        errors = []
        tickets_found = 0
        tickets_new = 0
        details_fetched = 0

        try:
            logger.info("Starting daily poll...")

            # Get display cities for city-based filtering
            display_cities = await self.db.get_display_cities(enabled_only=True)
            city_names = [city["name"] for city in display_cities]

            if not city_names:
                logger.warning("No enabled display cities found. Daily poll will search all tickets.")

            # Search window: last N days
            released_to = utcnow()
            released_from = released_to - timedelta(days=self.config.polling.poll_days_back)

            # Search with splitting if truncated
            if city_names:
                # Search per display city
                all_results = []
                seen_ticket_numbers = set()

                for city_name in city_names:
                    results = await self.client.search_tickets_with_split(
                        released_from=released_from,
                        released_to=released_to,
                        city=city_name,
                    )
                    for ticket in results:
                        num = ticket.get("ticketNumber")
                        if num and num not in seen_ticket_numbers:
                            seen_ticket_numbers.add(num)
                            all_results.append(ticket)

                tickets_found = len(all_results)
            else:
                # No cities, search everything
                results = await self.client.search_tickets_with_split(
                    released_from=released_from,
                    released_to=released_to,
                )
                tickets_found = len(results)
                all_results = results

            logger.info(f"Daily poll found {tickets_found} tickets")

            # Fetch details for ALL tickets so member responses stay fresh
            ticket_numbers = [t.get("ticketNumber") for t in all_results if t.get("ticketNumber")]

            # Check which are new (for logging)
            new_ticket_numbers = []
            existing_tickets_map = {}  # ticket_num -> db row
            for num in ticket_numbers:
                existing = await self.db.get_ticket(num)
                if not existing:
                    new_ticket_numbers.append(num)
                else:
                    existing_tickets_map[num] = existing

            tickets_new = len(new_ticket_numbers)
            logger.info(f"Daily poll: {tickets_new} new tickets, fetching details for all {len(ticket_numbers)}...")

            # Fetch details for all tickets (new and existing) to keep member responses current
            details_map = {}
            if ticket_numbers:
                details_map = await self.client.get_ticket_details_batch(ticket_numbers)
                details_fetched = len(details_map)

            # Upsert all tickets (new and existing)
            for search_result in all_results:
                ticket_num = search_result.get("ticketNumber")
                if not ticket_num:
                    continue

                # Determine details: fresh from API, or preserve from DB raw_json
                if ticket_num in details_map:
                    details = details_map[ticket_num]
                else:
                    # Existing ticket — recover details from stored raw_json
                    existing_ticket = existing_tickets_map.get(ticket_num)
                    if existing_ticket and existing_ticket.get("raw_json"):
                        try:
                            stored = json.loads(existing_ticket["raw_json"])
                            details = stored.get("details", {})
                        except (json.JSONDecodeError, TypeError):
                            details = {}
                    else:
                        details = {}

                # Extract coordinates from whatever details we have
                if details:
                    lat, lon = extract_coordinates_from_details(details)
                else:
                    # No details at all — preserve coords from DB
                    existing_ticket = existing_tickets_map.get(ticket_num)
                    if existing_ticket:
                        lat = existing_ticket.get("latitude")
                        lon = existing_ticket.get("longitude")
                    else:
                        lat, lon = None, None

                # Classify type
                raw_type = search_result.get("ticketType", "NORMAL")
                classified = classify_ticket_type(raw_type)

                # Parse releasedAt
                released_at_str = search_result.get("releasedAt")
                released_at = None
                if released_at_str:
                    try:
                        released_at = datetime.fromisoformat(released_at_str.replace("Z", "+00:00"))
                    except Exception:
                        pass

                # Upsert
                is_new = await self.db.upsert_ticket(
                    ticket_number=ticket_num,
                    state_code=self.config.api.state,
                    ticket_type=classified,
                    status=search_result.get("status", "Unknown"),
                    call_date=search_result.get("callDate"),
                    released_at=released_at,
                    county=search_result.get("county"),
                    city=search_result.get("city"),
                    address=search_result.get("address"),
                    cross_street=search_result.get("crossStreet"),
                    latitude=lat,
                    longitude=lon,
                    raw_json={**search_result, "details": details},
                )

            # Check notification areas for new tickets
            await self._check_notification_areas(all_results)

            # Cleanup old tickets
            deleted = await self.db.cleanup_old_tickets(self.config.tickets.retention_days)
            if deleted > 0:
                logger.info(f"Cleaned up {deleted} old tickets")

            duration = None
            cursor = await self.db.db.execute(
                "SELECT started_at FROM poll_runs WHERE id = ?", (poll_run_id,)
            )
            row = await cursor.fetchone()
            if row:
                started = _parse_dt(row["started_at"])
                duration = (utcnow() - started).total_seconds()

            await self.db.complete_poll_run(
                poll_run_id=poll_run_id,
                tickets_found=tickets_found,
                tickets_new=tickets_new,
                details_fetched=details_fetched,
                errors=errors if errors else None,
            )

            logger.info(
                f"Daily poll completed: {tickets_found} found, "
                f"{tickets_new} new, {details_fetched} details fetched, "
                f"{duration:.1f}s"
            )

        except Exception as e:
            logger.exception(f"Daily poll failed: {e}")
            errors.append(str(e))
            await self.db.fail_poll_run(poll_run_id, str(e))

        finally:
            self._poll_lock = False

    async def run_hourly_poll(self):
        """
        Hourly poll: fetch damage/exposed tickets only.
        
        - Searches with ticketType filter for DAMAGE or EXPOSED
        - Uses all display cities for city-based filtering
        - Fetches details for new tickets
        """
        if self._poll_lock:
            logger.info("Hourly poll skipped (already running)")
            return

        self._poll_lock = True
        poll_run_id = await self.db.start_poll_run("hourly")
        errors = []
        tickets_found = 0
        tickets_new = 0
        details_fetched = 0

        try:
            logger.info("Starting hourly damage/exposed poll...")

            # Get display cities
            display_cities = await self.db.get_display_cities(enabled_only=True)
            city_names = [city["name"] for city in display_cities]

            released_to = utcnow()
            released_from = released_to - timedelta(days=self.config.polling.poll_days_back)

            # Search for damage/exposed tickets
            all_results = []
            seen_ticket_numbers = set()

            if city_names:
                for city_name in city_names:
                    # Try DAMAGE first, then EXPOSED (API may not support comma-separated types)
                    for ticket_type in ["DAMAGE", "EXPOSED"]:
                        results = await self.client.search_tickets_with_split(
                            released_from=released_from,
                            released_to=released_to,
                            ticket_type=ticket_type,
                            city=city_name,
                        )
                        for ticket in results:
                            num = ticket.get("ticketNumber")
                            if num and num not in seen_ticket_numbers:
                                seen_ticket_numbers.add(num)
                                all_results.append(ticket)
            else:
                # No cities, search everything
                for ticket_type in ["DAMAGE", "EXPOSED"]:
                    results = await self.client.search_tickets_with_split(
                        released_from=released_from,
                        released_to=released_to,
                        ticket_type=ticket_type,
                    )
                    for ticket in results:
                        num = ticket.get("ticketNumber")
                        if num and num not in seen_ticket_numbers:
                            seen_ticket_numbers.add(num)
                            all_results.append(ticket)

            tickets_found = len(all_results)
            logger.info(f"Hourly poll found {tickets_found} damage/exposed tickets")

            # Check which are new (for logging)
            new_ticket_numbers = []
            existing_tickets_map = {}  # ticket_num -> db row
            all_ticket_numbers = [t.get("ticketNumber") for t in all_results if t.get("ticketNumber")]
            for num in all_ticket_numbers:
                existing = await self.db.get_ticket(num)
                if not existing:
                    new_ticket_numbers.append(num)
                else:
                    existing_tickets_map[num] = existing

            tickets_new = len(new_ticket_numbers)

            # Fetch details for all tickets to keep member responses current
            details_map = {}
            if all_ticket_numbers:
                details_map = await self.client.get_ticket_details_batch(all_ticket_numbers)
                details_fetched = len(details_map)

            # Upsert all tickets
            for search_result in all_results:
                ticket_num = search_result.get("ticketNumber")
                if not ticket_num:
                    continue

                # Determine details: fresh from API, or preserve from DB raw_json
                if ticket_num in details_map:
                    details = details_map[ticket_num]
                else:
                    existing_ticket = existing_tickets_map.get(ticket_num)
                    if existing_ticket and existing_ticket.get("raw_json"):
                        try:
                            stored = json.loads(existing_ticket["raw_json"])
                            details = stored.get("details", {})
                        except (json.JSONDecodeError, TypeError):
                            details = {}
                    else:
                        details = {}

                # Extract coordinates from whatever details we have
                if details:
                    lat, lon = extract_coordinates_from_details(details)
                else:
                    existing_ticket = existing_tickets_map.get(ticket_num)
                    if existing_ticket:
                        lat = existing_ticket.get("latitude")
                        lon = existing_ticket.get("longitude")
                    else:
                        lat, lon = None, None

                raw_type = search_result.get("ticketType", "DAMAGE")
                classified = classify_ticket_type(raw_type)

                released_at_str = search_result.get("releasedAt")
                released_at = None
                if released_at_str:
                    try:
                        released_at = datetime.fromisoformat(released_at_str.replace("Z", "+00:00"))
                    except Exception:
                        pass

                await self.db.upsert_ticket(
                    ticket_number=ticket_num,
                    state_code=self.config.api.state,
                    ticket_type=classified,
                    status=search_result.get("status", "Unknown"),
                    call_date=search_result.get("callDate"),
                    released_at=released_at,
                    county=search_result.get("county"),
                    city=search_result.get("city"),
                    address=search_result.get("address"),
                    cross_street=search_result.get("crossStreet"),
                    latitude=lat,
                    longitude=lon,
                    raw_json={**search_result, "details": details},
                )

            duration = None
            cursor = await self.db.db.execute(
                "SELECT started_at FROM poll_runs WHERE id = ?", (poll_run_id,)
            )
            row = await cursor.fetchone()
            if row:
                started = _parse_dt(row["started_at"])
                duration = (utcnow() - started).total_seconds()

            await self.db.complete_poll_run(
                poll_run_id=poll_run_id,
                tickets_found=tickets_found,
                tickets_new=tickets_new,
                details_fetched=details_fetched,
                errors=errors if errors else None,
            )

            logger.info(
                f"Hourly poll completed: {tickets_found} found, "
                f"{tickets_new} new, {details_fetched} details fetched, "
                f"{duration:.1f}s"
            )

        except Exception as e:
            logger.exception(f"Hourly poll failed: {e}")
            errors.append(str(e))
            await self.db.fail_poll_run(poll_run_id, str(e))

        finally:
            self._poll_lock = False

    async def _check_notification_areas(self, search_results: list[dict]):
        """
        Check notification areas for new tickets and send alerts.
        
        For each enabled notification area:
        - Filter tickets by point-in-polygon (Shapely)
        - Find tickets not already notified for this area
        - Send email/Discord if any new matches
        
        Checks BOTH the current search results AND all cached tickets in the DB,
        so notification areas that don't overlap any display city still work.
        """
        from shapely import wkt as shapely_wkt
        from shapely.geometry import Point
        from shapely.prepared import prep

        notification_areas = await self.db.get_notification_areas(enabled_only=True)

        if not notification_areas:
            return

        logger.info(f"Checking {len(notification_areas)} notification area(s)...")

        # Build a unified set of ticket numbers to check:
        # 1. From the current search results (city-scoped)
        # 2. From all cached tickets in DB (catches areas outside display cities)
        ticket_numbers_to_check = set()
        for sr in search_results:
            num = sr.get("ticketNumber")
            if num:
                ticket_numbers_to_check.add(num)

        # Also add all DB tickets with coordinates
        all_db_tickets = await self.db.get_all_tickets(retention_days=self.config.tickets.retention_days)
        for t in all_db_tickets:
            if t.get("latitude") is not None and t.get("longitude") is not None:
                ticket_numbers_to_check.add(t["ticket_number"])

        logger.info(
            f"Notification check scope: {len(search_results)} search results + "
            f"{len(all_db_tickets)} DB tickets = {len(ticket_numbers_to_check)} unique to check"
        )

        for area in notification_areas:
            area_id = area["id"]
            area_name = area["name"]
            area_wkt = area["wkt"]

            try:
                polygon = prep(shapely_wkt.loads(area_wkt))
            except Exception as e:
                logger.warning(f"Invalid WKT for notification area '{area_name}': {e}")
                continue

            # Find tickets in this area
            matching_tickets = []
            new_matching_tickets = []

            for ticket_num in ticket_numbers_to_check:
                ticket = await self.db.get_ticket(ticket_num)
                if not ticket or ticket["latitude"] is None or ticket["longitude"] is None:
                    continue

                point = Point(ticket["longitude"], ticket["latitude"])
                if polygon.contains(point):
                    matching_tickets.append(ticket)

                    # Check if already notified for this area
                    already_notified = await self.db.has_ticket_been_notified(ticket_num, area_id)
                    if not already_notified:
                        new_matching_tickets.append(ticket)

            logger.info(
                f"Notification area '{area_name}': {len(matching_tickets)} tickets total, "
                f"{len(new_matching_tickets)} new"
            )

            # Send notifications for new tickets
            if new_matching_tickets:
                await self._send_notifications(area_id, area_name, new_matching_tickets)

    async def _send_notifications(self, area_id: int, area_name: str, tickets: list[dict]):
        """Send email and/or Discord notifications for matching tickets."""
        email_sent = False
        discord_sent = False
        
        # Sort by age (newest first) — released_at descending, None/missing last
        tickets = sorted(
            tickets,
            key=lambda t: t.get("released_at") or "0000-01-01T00:00:00",
            reverse=True,
        )
        
        ticket_url_template = self.config.tickets.ticket_url_template
        webpage_url = self.config.notifications.webpage_url

        # Email notification
        email_config = self.config.notifications.email
        if email_config.enabled and email_config.username and email_config.password:
            notifier = EmailNotifier(
                smtp_host=email_config.smtp_host,
                smtp_port=email_config.smtp_port,
                username=email_config.username,
                password=email_config.password,
                recipient=email_config.recipient,
                ticket_url_template=ticket_url_template,
            )
            success = await notifier.send(tickets, area_name)
            if success:
                email_sent = True
                logger.info(f"Email notification sent for area '{area_name}' ({len(tickets)} tickets)")

        # Discord notification
        discord_config = self.config.notifications.discord
        if discord_config.enabled and discord_config.webhook_url:
            notifier = DiscordNotifier(
                webhook_url=discord_config.webhook_url,
                ticket_url_template=ticket_url_template,
                webpage_url=webpage_url,
            )
            success = await notifier.send(tickets, area_name)
            if success:
                discord_sent = True
                logger.info(f"Discord notification sent for area '{area_name}' ({len(tickets)} tickets)")

        # Mark tickets as notified
        for ticket in tickets:
            ticket_num = ticket.get("ticket_number")
            if not ticket_num:
                continue

            if email_sent:
                await self.db.mark_ticket_notified(ticket_num, area_id, "email")
            if discord_sent:
                await self.db.mark_ticket_notified(ticket_num, area_id, "discord")


def setup_scheduler(
    config: Config,
    database: Database,
    client: JULIEClient,
) -> tuple[AsyncIOScheduler, PollService]:
    """
    Set up APScheduler with daily and hourly cron jobs.
    
    Returns the scheduler and the poll service (caller must start the scheduler).
    """
    scheduler = AsyncIOScheduler()
    poll_service = PollService(config=config, database=database, client=client)

    # Parse daily poll cron (e.g., "0 6 * * *" -> minute=0, hour=6)
    daily_parts = config.polling.daily_poll_cron.split()
    if len(daily_parts) == 5:
        trigger = CronTrigger(
            minute=daily_parts[0],
            hour=daily_parts[1],
            day=daily_parts[2],
            month=daily_parts[3],
            day_of_week=daily_parts[4],
        )
    else:
        # Fallback: every day at 6 AM
        trigger = CronTrigger(hour=6, minute=0)

    scheduler.add_job(
        poll_service.run_daily_poll,
        trigger=trigger,
        id="daily_poll",
        name="Daily Poll (All Tickets)",
        max_instances=1,
        coalesce=True,
        misfire_grace_time=3600,  # 1 hour grace if missed
    )

    # Parse hourly poll cron (default: "0 * * * *" -> every hour on the hour)
    hourly_parts = config.polling.hourly_poll_cron.split()
    if len(hourly_parts) == 5:
        trigger = CronTrigger(
            minute=hourly_parts[0],
            hour=hourly_parts[1],
            day=hourly_parts[2],
            month=hourly_parts[3],
            day_of_week=hourly_parts[4],
        )
    else:
        # Fallback: every hour
        trigger = CronTrigger(minute=0)

    scheduler.add_job(
        poll_service.run_hourly_poll,
        trigger=trigger,
        id="hourly_poll",
        name="Hourly Poll (Damage/Exposed)",
        max_instances=1,
        coalesce=True,
        misfire_grace_time=3600,
    )

    logger.info(
        f"Scheduler configured: daily poll ({config.polling.daily_poll_cron}), "
        f"hourly poll ({config.polling.hourly_poll_cron})"
    )

    return scheduler, poll_service
