"""Diagnostics: the full journals, with addresses masked."""

from __future__ import annotations

import re
import time
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util

from .event import format_line
from .manager import BlackboxManager, Node
from .model import Outage

_IPV4 = re.compile(r"\b\d{1,3}(?:\.\d{1,3}){3}\b")
_MAC = re.compile(r"\b[0-9A-Fa-f]{2}(?:[:.\-][0-9A-Fa-f]{2}){5}\b")


def _mask(text: str) -> str:
    return _MAC.sub("**MAC**", _IPV4.sub("**IP**", text))


def _outage(outage: Outage) -> dict[str, Any]:
    return {
        "started": dt_util.utc_from_timestamp(outage.start).isoformat(),
        "duration": outage.duration,
        "announced": outage.announced,
        "cause": None if outage.cause is None else outage.cause.value,
        "restart": outage.reboot.value,
        "reset_reason": outage.reset_reason,
        "firmware_changed": outage.firmware_changed,
        "wifi_signal": outage.wifi_signal,
        "together": list(outage.together),
        "last_line_age": outage.last_line_age,
        "lines": [_mask(format_line(line, outage.start)) for line in outage.lines],
    }


def _node(node: Node) -> dict[str, Any]:
    journal = node.journal
    recorder = node.recorder
    now = time.time()
    return {
        "name": journal.name,
        "reachable": journal.connected,
        "away_since": (
            None
            if journal.away_since is None
            else dt_util.utc_from_timestamp(journal.away_since).isoformat()
        ),
        "esphome_version": journal.esphome_version,
        "compilation_time": journal.compilation_time,
        "log_level": recorder.log_level,
        "restart_detection": journal.uptime is not None,
        "reset_reason_available": journal.has_reset_reason,
        "sleeps_by_design": recorder.deep_sleep,
        "last_connection_error": (
            None if recorder.last_error is None else _mask(recorder.last_error)
        ),
        "outages_24h": journal.count_since(now, 86400.0),
        "outages": [_outage(outage) for outage in journal.outages],
        "lines_since_last_outage": [
            _mask(format_line(line)) for line in journal.recent_lines
        ],
    }


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: ConfigEntry
) -> dict[str, Any]:
    manager: BlackboxManager = entry.runtime_data
    return {
        "options": dict(entry.options),
        "nodes": [_node(node) for node in manager.nodes.values()],
    }
