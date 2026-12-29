"""Configuration loader for Ticket Dashboard."""

import yaml
from pathlib import Path
from dataclasses import dataclass, field
from typing import Optional


@dataclass
class APIConfig:
    base_url: str = "https://julie.iprism.occinc.com"
    state: str = "IL"
    request_delay_seconds: float = 0.5
    max_retries: int = 3
    retry_backoff_base: int = 2


@dataclass
class PollingConfig:
    poll_on_startup: bool = True
    daily_poll_cron: str = "0 6 * * *"
    hourly_poll_cron: str = "0 * * * *"
    poll_days_back: int = 7


@dataclass
class TicketConfig:
    retention_days: int = 7
    max_results_display: int = 1000
    ticket_url_template: str = "https://julie.iprism.occinc.com/search-tickets/IL/###"
    map_embed_url_template: str = "https://julie.iprism.occinc.com/v1/public/tickets/IL/###/map"
    age_slider_default: float = 7  # Initial slider position (days); clamped to [min=1, max=retention_days]


@dataclass
class ColorConfig:
    normal: str = "#3B82F6"
    emergency: str = "#EF4444"
    damage: str = "#A855F7"
    pin_radius: int = 8


@dataclass
class EmailConfig:
    enabled: bool = False
    smtp_host: str = "smtp.gmail.com"
    smtp_port: int = 587
    username: str = ""
    password: str = ""
    recipient: str = ""


@dataclass
class DiscordConfig:
    enabled: bool = False
    webhook_url: str = ""


@dataclass
class NotificationConfig:
    webpage_url: str = ""
    email: EmailConfig = field(default_factory=EmailConfig)
    discord: DiscordConfig = field(default_factory=DiscordConfig)


@dataclass
class DatabaseConfig:
    path: str = "data/app.db"


@dataclass
class LoggingConfig:
    level: str = "INFO"
    file: str = "logs/app.log"
    max_bytes: int = 10485760
    backup_count: int = 5


@dataclass
class ServerConfig:
    host: str = "0.0.0.0"
    port: int = 8000


@dataclass
class Config:
    api: APIConfig = field(default_factory=APIConfig)
    polling: PollingConfig = field(default_factory=PollingConfig)
    tickets: TicketConfig = field(default_factory=TicketConfig)
    colors: ColorConfig = field(default_factory=ColorConfig)
    notifications: NotificationConfig = field(default_factory=NotificationConfig)
    database: DatabaseConfig = field(default_factory=DatabaseConfig)
    logging: LoggingConfig = field(default_factory=LoggingConfig)
    server: ServerConfig = field(default_factory=ServerConfig)


def load_config(config_path: str | Path = "config.yaml") -> Config:
    """Load configuration from YAML file."""
    path = Path(config_path)
    
    if not path.exists():
        return Config()
    
    with open(path, "r") as f:
        data = yaml.safe_load(f) or {}
    
    # Build config from nested dicts
    api_data = data.get("api", {})
    polling_data = data.get("polling", {})
    tickets_data = data.get("tickets", {})
    colors_data = data.get("colors", {})
    notifications_data = data.get("notifications", {})
    email_data = notifications_data.get("email", {})
    discord_data = notifications_data.get("discord", {})
    database_data = data.get("database", {})
    logging_data = data.get("logging", {})
    server_data = data.get("server", {})
    
    return Config(
        api=APIConfig(**api_data),
        polling=PollingConfig(**polling_data),
        tickets=TicketConfig(**tickets_data),
        colors=ColorConfig(**colors_data),
        notifications=NotificationConfig(
            webpage_url=notifications_data.get("webpage_url", ""),
            email=EmailConfig(**email_data),
            discord=DiscordConfig(**discord_data),
        ),
        database=DatabaseConfig(**database_data),
        logging=LoggingConfig(**logging_data),
        server=ServerConfig(**server_data),
    )
