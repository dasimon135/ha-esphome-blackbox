"""Constants for ESPHome Blackbox."""

from __future__ import annotations

DOMAIN = "esphome_blackbox"
ESPHOME_DOMAIN = "esphome"

CONF_LOG_LEVEL = "log_level"
CONF_EXCLUDED = "excluded"
CONF_THRESHOLD = "threshold"
CONF_WINDOW_MINUTES = "window_minutes"

LOG_LEVELS = ("error", "warn", "info", "debug")
DEFAULT_LOG_LEVEL = "warn"
DEFAULT_THRESHOLD = 5
DEFAULT_WINDOW_MINUTES = 60

# Lines kept in memory per node, and frozen into an outage when it starts.
LINES_KEPT = 50
# Outages kept per node, and for how long.
MAX_OUTAGES = 100
RETENTION_DAYS = 30

# After a reconnection, how long to wait for the uptime sensor to publish
# before closing the outage with "restart unknown". The ESPHome uptime sensor
# updates every 60 s by default.
RESOLVE_GRACE_SECONDS = 75

# Outages of different nodes that start this close together are reported as one
# event. A silent loss is only noticed when the API keep-alive gives up: a ping
# every 20 s, abandoned after 4.5 times that, so up to 90 s apart.
TOGETHER_SECONDS = 90

# Lines carried by the event entity (the full set is in diagnostics).
EVENT_LINES = 25
# Lines per outage sent to the card.
CARD_LINES = 25

SAVE_DELAY_SECONDS = 30
TICK_MINUTES = 5

STORAGE_VERSION = 1
STORAGE_KEY = DOMAIN

SIGNAL_NODE_ADDED = f"{DOMAIN}_node_added"


def signal_node_update(mac: str) -> str:
    """Dispatcher signal sent when a node's journal changed."""
    return f"{DOMAIN}_update_{mac}"


def signal_node_outage(mac: str) -> str:
    """Dispatcher signal sent when a node's outage was closed."""
    return f"{DOMAIN}_outage_{mac}"
