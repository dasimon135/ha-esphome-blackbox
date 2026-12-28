"""The WebSocket command the card calls: recent outages of every node.

Published on demand rather than on a sensor: the log lines are bulky, and a
dashboard only needs them while the card is on screen. Read-only, and open to
any signed-in user, like the event entity that already carries the same lines.
"""

from __future__ import annotations

import time
from typing import Any

import voluptuous as vol

from homeassistant.components import websocket_api
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant, callback

from .const import CARD_LINES, DOMAIN, RETENTION_DAYS
from .manager import BlackboxManager, Node
from .model import Outage

COMMAND = f"{DOMAIN}/outages"


@callback
def async_register_commands(hass: HomeAssistant) -> None:
    """Register the card's command. Safe to call again on a reload."""
    websocket_api.async_register_command(hass, ws_outages)


def _outage(outage: Outage) -> dict[str, Any]:
    return {
        "start": outage.start,
        # Both None while the node is still away.
        "end": outage.end,
        "cause": None if outage.cause is None else outage.cause.value,
        "reset_reason": outage.reset_reason,
        "wifi_signal": outage.wifi_signal,
        "together": list(outage.together),
        "lines": [[line.ts, line.level, line.text] for line in outage.lines[-CARD_LINES:]],
    }


def _node(node: Node, floor: float) -> dict[str, Any]:
    journal = node.journal
    return {
        "id": node.mac,
        "name": journal.name,
        "reachable": journal.connected,
        "restart_detection": journal.uptime is not None,
        "outages": [
            _outage(outage)
            for outage in journal.all_outages
            if outage.end is None or outage.start >= floor
        ],
    }


def describe(manager: BlackboxManager, hours: int, now: float) -> dict[str, Any]:
    """What the card draws. Nodes that sleep by design are left out."""
    floor = now - hours * 3600.0
    return {
        "now": now,
        "hours": hours,
        "nodes": [
            _node(node, floor)
            for node in manager.nodes.values()
            if not node.recorder.deep_sleep
        ],
    }


@websocket_api.websocket_command(
    {
        vol.Required("type"): COMMAND,
        vol.Optional("hours", default=24): vol.All(int, vol.Range(1, RETENTION_DAYS * 24)),
    }
)
@callback
def ws_outages(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Answer with every node's outages, or say Blackbox is not running."""
    entries = hass.config_entries.async_entries(DOMAIN)
    if not entries or entries[0].state is not ConfigEntryState.LOADED:
        connection.send_error(msg["id"], "not_loaded", "ESPHome Blackbox is not loaded")
        return
    connection.send_result(msg["id"], describe(entries[0].runtime_data, msg["hours"], time.time()))
