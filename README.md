# 811 Ticket Dashboard

A self-hosted dashboard for monitoring Illinois 811 underground utility locate tickets from the JULIE/iPrism public API. Displays tickets on an OpenLayers map with color-coded, age-fading pins, city-based display filtering, WKT notification areas, bookmarks, Gmail/Discord notifications, and a mobile GPS proximity search page.

## Features

- **Map view** — OpenLayers + OSM standard tiles, no clustering
- **Display cities** — named town/city settings that filter tickets via the API `city` parameter; toggle visibility per city; add/edit/delete from sidebar (no WKT drawing required)
- **Notification areas** — separate WKT polygons that trigger email (Gmail SMTP) and/or Discord webhook alerts when the daily poll finds new tickets inside them; draw on map or paste WKT text
- **Color-coded pins** — Normal / Emergency / Damage, configurable hex colors in `config.yaml`; opacity fades with ticket age up to a configurable retention window
- **Dig-site shapes** — click a pin to render its excavation outline(s) on the map (from `digSiteCircleCentres` or `digSiteShapes`); auto-pan prevents popup from obscuring shapes
- **Bookmarks** — star a ticket from its popup; bookmarked tickets stay visible indefinitely
- **Polling** — daily poll (all statuses, per city) + hourly poll (damage/exposed only, per city), scheduled via APScheduler in-process
- **Ticket details** — compact popup with essential fields (type, cross street, type of work, work done for); "View Full Details" modal showing member responses table and embedded map image from JULIE/iPrism
- **Auto-linked tickets** — ticket numbers link to JULIE/iPrism search page via configurable URL template
- **Dark/light mode** — toggle in sidebar footer (dark default), persisted in localStorage; applies to dashboard, health page, and nearby page
- **Nearby search** (`/nearby`) — mobile GPS proximity page: browser geolocation, configurable radius (default 1000 ft) and date range (default 14 days), results list with distance, click-to-zoom popup
- **Health page** — `/health` shows stats, recent poll runs, cities, notification areas, and config summary

## Requirements

- Python 3.12+
- Linux VPS recommended for production (systemd deployment); Windows works for development

## Quick Start (Development)

```bash
cd ticket-dashboard
python -m venv venv
source venv/bin/activate        # Windows: venv\Scripts\activate
pip install -r requirements.txt
python main.py
```

Open http://localhost:8000

## Configuration

All settings live in `config.yaml`. **Restart required** after changes.

### Key sections

| Section | Purpose |
|---------|---------|
| `api` | Base URL, state code, request delay, retry settings |
| `polling` | Daily/hourly cron expressions, poll window (days back), startup poll flag |
| `tickets` | Retention days (pin fade + DB cleanup), ticket URL template, map embed URL template |
| `colors` | Pin colors (hex) and radius |
| `notifications.email` | SMTP host/port/credentials, recipient |
| `notifications.discord` | Webhook URL |
| `database` | SQLite path (`data/app.db`) |
| `logging` | Log file path, rotation size/count |
| `server` | Host and port |

### Ticket URLs

Two URL templates in the `tickets` section control external links:

- **`ticket_url_template`** — link to the ticket on JULIE/iPrism (used in popup and modal)
  - Example: `https://julie.iprism.occinc.com/search-tickets/IL/###`
  - `###` is replaced with the ticket number
- **`map_embed_url_template`** — PNG image of the ticket location (embedded in modal)
  - Example: `https://julie.iprism.occinc.com/v1/public/tickets/IL/###/map`
  - Returns a map image or 404 if unavailable

Both are exposed to the frontend via `/api/config` and Jinja2 seed data.

### Notifications

Notifications activate automatically when credentials are present — no separate enable flag. Email uses Gmail SMTP (app password recommended); Discord posts a rich embed per notification area. Deduplication is tracked per ticket per area so you're only notified about **new** tickets.

## Deployment (Linux VPS + systemd)

```bash
# 1. Create user and directory
sudo useradd -r -s /usr/sbin/nologin ticketdash
sudo mkdir -p /opt/ticket-dashboard
sudo chown ticketdash:ticketdash /opt/ticket-dashboard

# 2. Copy project files
scp -r ticket-dashboard/ user@vps:/tmp/
ssh user@vps
sudo mv /tmp/ticket-dashboard/* /opt/ticket-dashboard/
sudo chown -R ticketdash:ticketdash /opt/ticket-dashboard

# 3. Create virtualenv and install dependencies
cd /opt/ticket-dashboard
sudo -u ticketdash python3.12 -m venv venv
sudo -u ticketdash ./venv/bin/pip install -r requirements.txt

# 4. Edit config.yaml (notifications, cron times, etc.)
sudo -u ticketdash mv config.yaml.example config.yaml
sudo -u ticketdash nano config.yaml

# 5. Install systemd service
sudo cp ticket-dashboard.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now ticket-dashboard

# 6. Check status
systemctl status ticket-dashboard
curl http://localhost:8000/health
```

Logs write to `logs/app.log` with rotation (both the Python logger and systemd capture stdout/stderr).

## API Endpoints

| Method | Path | Description |
|--------|------|-------------|
| GET | `/` | Main dashboard |
| GET | `/nearby` | Mobile GPS proximity search page |
| GET | `/health` | Health/status page |
| GET | `/api/tickets` | Tickets in enabled display cities (or filtered by `?city_ids=1,2`) |
| GET | `/api/tickets/{number}` | Full ticket details including raw JSON |
| POST | `/api/tickets/{number}/bookmark` | Bookmark a ticket |
| DELETE | `/api/tickets/{number}/bookmark` | Remove bookmark |
| GET | `/api/bookmarks` | List bookmarked tickets |
| GET/POST | `/api/display-cities` | List / create display cities |
| PUT/DELETE | `/api/display-cities/{id}` | Update / delete display city |
| GET/POST | `/api/notification-areas` | List / create notification areas |
| PUT/DELETE | `/api/notification-areas/{id}` | Update / delete notification area |
| GET | `/api/config` | Public config (colors, retention, URL templates) for frontend |
| GET | `/api/nearby/tickets` | GPS proximity search (`?lat&lon&radius_ft=1000&days_back=14`) |

## Project Structure

```
ticket-dashboard/
├── main.py              # App factory, lifespan, logging setup
├── routes.py            # FastAPI routes
├── api_client.py        # JULIE/iPrism async API client
├── scheduler.py         # APScheduler poll jobs (daily + hourly)
├── db_operations.py     # Database CRUD class
├── models.py            # SQLite schema + init
├── notifications.py     # Email + Discord notifiers
├── config_loader.py     # YAML config loader (dataclasses)
├── config.yaml          # All settings
├── requirements.txt
├── ticket-dashboard.service  # systemd unit
├── templates/
│   ├── index.html       # Main dashboard
│   ├── nearby.html      # Mobile GPS proximity search page
│   └── health.html      # Health page
├── static/
│   ├── js/app.js        # Map, areas, tickets, bookmarks, theme logic
│   ├── css/style.css    # Sidebar, popup, pin styles + CSS custom properties (dark/light themes)
│   └── vendor/          # OpenLayers 4.6.5 + Bootstrap 5.3.3 (bundled)
├── tests/
│   └── test_smoke.py    # Basic pytest smoke tests
├── data/                # SQLite database (gitignored)
└── logs/                # Rotating log files (gitignored)
```

## Running Tests

```bash
pip install pytest pytest-asyncio
pytest tests/ -v
```

## Backups

No export/import built in — back up by copying the SQLite file:

```bash
cp data/app.db /backups/app-$(date +%Y%m%d).db
```

## Troubleshooting

| Symptom | Fix |
|---------|-----|
| No tickets on map | Check display cities exist and are enabled; check `/health` for poll runs |
| Poll errors in health page | Usually API rate limiting — increase `api.request_delay_seconds` |
| Email not sending | Verify Gmail app password (not account password); check `logs/app.log` |
| Discord 404 | Webhook URL expired or wrong channel permissions |
| Pins all faded out | Increase `tickets.retention_days` or bookmark important tickets |
| Map image missing in modal | Ticket may not have a map yet, or API returned 404 (normal for some tickets) |
| Nearby page shows no results | Check browser geolocation permission; verify radius/days settings; try larger radius (2000+ ft) |
| Theme toggle not working | Check localStorage key `ticket-dash-theme`; clear and reload if corrupted |

## AI Disclosure
This project is nearly entirely written using only local AI (Qwen4-35B-A3B)