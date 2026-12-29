"""Main entry point for Ticket Dashboard."""

import logging
from logging.handlers import RotatingFileHandler
from contextlib import asynccontextmanager
from pathlib import Path

import uvicorn
from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from config_loader import load_config, Config
from models import init_database
from db_operations import Database
from api_client import JULIEClient
from scheduler import setup_scheduler
from routes import router


# ==================== Logging Setup ====================

def setup_logging(config: Config):
    """Configure logging with file rotation and console output."""
    log_level = getattr(logging, config.logging.level.upper(), logging.INFO)
    log_file = Path(config.logging.file)
    log_file.parent.mkdir(parents=True, exist_ok=True)

    # Root logger
    root_logger = logging.getLogger()
    root_logger.setLevel(log_level)

    # Remove existing handlers
    for handler in root_logger.handlers[:]:
        root_logger.removeHandler(handler)

    # File handler with rotation
    file_handler = RotatingFileHandler(
        log_file,
        maxBytes=config.logging.max_bytes,
        backupCount=config.logging.backup_count,
    )
    file_handler.setLevel(log_level)
    file_formatter = logging.Formatter(
        "%(asctime)s - %(name)s - %(levelname)s - %(message)s"
    )
    file_handler.setFormatter(file_formatter)
    root_logger.addHandler(file_handler)

    # Console handler
    console_handler = logging.StreamHandler()
    console_handler.setLevel(log_level)
    console_formatter = logging.Formatter("%(levelname)s - %(message)s")
    console_handler.setFormatter(console_formatter)
    root_logger.addHandler(console_handler)


# ==================== App Lifespan ====================

@asynccontextmanager
async def lifespan(app: FastAPI):
    """Startup and shutdown logic."""
    logger = logging.getLogger(__name__)

    # Startup
    config: Config = app.state.config
    logger.info("Starting Ticket Dashboard...")

    # Initialize database
    db_path = Path(config.database.path)
    db = await init_database(db_path)
    database = Database(db)
    app.state.database = database
    logger.info(f"Database initialized at {db_path}")

    # Create API client (long-lived, reused by scheduler and routes)
    client = JULIEClient(
        base_url=config.api.base_url,
        state=config.api.state,
        request_delay=config.api.request_delay_seconds,
        max_retries=config.api.max_retries,
        retry_backoff_base=config.api.retry_backoff_base,
    )
    await client.__aenter__()  # Initialize httpx client
    app.state.client = client
    logger.info(f"API client initialized for {config.api.base_url}")

    # Setup scheduler
    scheduler, poll_service = setup_scheduler(config=config, database=database, client=client)
    app.state.scheduler = scheduler
    app.state.poll_service = poll_service
    scheduler.start()
    logger.info("Scheduler started")

    # Optional: poll on startup (only if at least one display city exists)
    if config.polling.poll_on_startup:
        cities = await database.get_display_cities(enabled_only=True)
        if cities:
            logger.info("Polling on startup enabled, triggering initial daily poll...")
            await poll_service.run_daily_poll()
        else:
            logger.info("Polling on startup enabled but no display cities configured — skipping. Add cities and click Refresh.")

    logger.info(f"Ticket Dashboard ready at http://{config.server.host}:{config.server.port}")

    yield

    # Shutdown
    logger.info("Shutting down Ticket Dashboard...")

    scheduler.shutdown(wait=False)
    logger.info("Scheduler stopped")

    await client.__aexit__(None, None, None)
    logger.info("API client closed")

    await db.close()
    logger.info("Database connection closed")


# ==================== App Factory ====================

def create_app(config_path: str | Path = "config.yaml") -> FastAPI:
    """Create and configure the FastAPI app."""
    # Load config
    config = load_config(config_path)

    # Setup logging
    setup_logging(config)

    logger = logging.getLogger(__name__)
    logger.info(f"Loaded configuration from {config_path}")

    # Create app
    app = FastAPI(
        title="Ticket Dashboard",
        description="811 ticket monitoring with JULIE/iPrism API",
        version="1.0.0",
        lifespan=lifespan,
    )

    # Store config in app state
    app.state.config = config

    # Mount static files
    static_dir = Path("static")
    static_dir.mkdir(exist_ok=True)
    app.mount("/static", StaticFiles(directory="static"), name="static")

    # Include routes
    app.include_router(router)

    return app


# ==================== Main Entry Point ====================

app = create_app()


if __name__ == "__main__":
    import sys

    # Allow passing config path as CLI arg
    config_path = sys.argv[1] if len(sys.argv) > 1 else "config.yaml"

    # Recreate app with custom config path
    app = create_app(config_path)

    # Run with uvicorn
    uvicorn.run(
        app,
        host=app.state.config.server.host,
        port=app.state.config.server.port,
        log_level="info",
    )
