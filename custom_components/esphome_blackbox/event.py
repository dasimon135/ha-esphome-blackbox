"""Event entity: fires when an outage is closed, with the lines before it."""

from __future__ import annotations

from datetime import datetime

from homeassistant.components.event import EventEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.util import dt as dt_util

from .const import EVENT_LINES, SIGNAL_NODE_ADDED, signal_node_outage
from .entity import BlackboxEntity
from .manager import BlackboxManager, Node
from .model import Cause, Line, Outage

LEVEL_LETTERS = {1: "E", 2: "W", 3: "I", 4: "C", 5: "D", 6: "V", 7: "VV"}


def format_line(line: Line, outage_start: float | None = None) -> str:
    """A line as shown to the user: local time, level, text.

    The date is added when the outage came on another day, so that an old line
    is not read as the last words before it.
    """
    stamp = dt_util.as_local(datetime.fromtimestamp(line.ts, dt_util.UTC))
    letter = LEVEL_LETTERS.get(line.level, "?")
    when = f"{stamp:%H:%M:%S}"
    if outage_start is not None:
        start = dt_util.as_local(datetime.fromtimestamp(outage_start, dt_util.UTC))
        if start.date() != stamp.date():
            when = f"{stamp:%Y-%m-%d %H:%M:%S}"
    return f"{when} {letter} {line.text}"


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    manager: BlackboxManager = entry.runtime_data

    @callback
    def _added(mac: str) -> None:
        if (node := manager.nodes.get(mac)) is not None:
            async_add_entities([OutageEvent(manager, node)])

    entry.async_on_unload(async_dispatcher_connect(hass, SIGNAL_NODE_ADDED, _added))
    async_add_entities([OutageEvent(manager, node) for node in manager.nodes.values()])


class OutageEvent(BlackboxEntity, EventEntity):
    """Fires once per outage, when the node is back and the cause is settled."""

    _attr_event_types = [cause.value for cause in Cause]
    # The lines are for notifications and automations, not for the database.
    _unrecorded_attributes = frozenset({"lines"})

    def __init__(self, manager: BlackboxManager, node: Node) -> None:
        super().__init__(manager, node, "outage")

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self.async_on_remove(
            async_dispatcher_connect(
                self.hass, signal_node_outage(self._node.mac), self._handle_outage
            )
        )

    @callback
    def _handle_outage(self, outage: Outage) -> None:
        if outage.cause is None:
            return
        self._trigger_event(
            outage.cause.value,
            {
                "started": dt_util.utc_from_timestamp(outage.start).isoformat(),
                "duration": None if outage.duration is None else round(outage.duration, 1),
                "announced": outage.announced,
                "restart": outage.reboot.value,
                "reset_reason": outage.reset_reason,
                "firmware_changed": outage.firmware_changed,
                "wifi_signal": outage.wifi_signal,
                "together": list(outage.together),
                "nodes_followed": len(self._manager.nodes),
                "last_line_age": (
                    None if outage.last_line_age is None else round(outage.last_line_age)
                ),
                "lines": [
                    format_line(line, outage.start) for line in outage.lines[-EVENT_LINES:]
                ],
            },
        )
        self.async_write_ha_state()
