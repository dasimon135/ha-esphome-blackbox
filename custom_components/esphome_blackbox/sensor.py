"""Sensors: outages in the last 24 hours, last outage, last cause."""

from __future__ import annotations

import time
from datetime import UTC, datetime
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorStateClass,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import SIGNAL_NODE_ADDED
from .entity import BlackboxEntity
from .manager import BlackboxManager, Node
from .model import Cause

DAY = 86400.0


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    manager: BlackboxManager = entry.runtime_data

    def _entities(node: Node) -> list[SensorEntity]:
        return [
            OutagesSensor(manager, node),
            LastOutageSensor(manager, node),
            LastCauseSensor(manager, node),
        ]

    @callback
    def _added(mac: str) -> None:
        if (node := manager.nodes.get(mac)) is not None:
            async_add_entities(_entities(node))

    entry.async_on_unload(async_dispatcher_connect(hass, SIGNAL_NODE_ADDED, _added))
    async_add_entities(
        [entity for node in manager.nodes.values() for entity in _entities(node)]
    )


class OutagesSensor(BlackboxEntity, SensorEntity):
    """How many times the node dropped off in the last 24 hours."""

    _attr_state_class = SensorStateClass.MEASUREMENT

    def __init__(self, manager: BlackboxManager, node: Node) -> None:
        super().__init__(manager, node, "outages_24h")

    @property
    def native_value(self) -> int:
        return self._node.journal.count_since(time.time(), DAY)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        journal = self._node.journal
        return {
            "suffered": journal.count_since(time.time(), DAY, suffered_only=True),
            "restart_detection": journal.uptime is not None,
            "reset_reason_available": journal.has_reset_reason,
            "reachable": journal.connected,
        }


class LastOutageSensor(BlackboxEntity, SensorEntity):
    """When the node last dropped off."""

    _attr_device_class = SensorDeviceClass.TIMESTAMP

    def __init__(self, manager: BlackboxManager, node: Node) -> None:
        super().__init__(manager, node, "last_outage")

    @property
    def native_value(self) -> datetime | None:
        outage = self._node.journal.last_outage
        return None if outage is None else datetime.fromtimestamp(outage.start, UTC)

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        outage = self._node.journal.last_outage
        if outage is None:
            return None
        return {
            "duration": None if outage.duration is None else round(outage.duration, 1),
            "announced": outage.announced,
            "restart": outage.reboot.value,
            "reset_reason": outage.reset_reason,
            "wifi_signal": outage.wifi_signal,
            "together": list(outage.together),
            "nodes_followed": len(self._manager.nodes),
            "last_line_age": (
                None if outage.last_line_age is None else round(outage.last_line_age)
            ),
        }


class LastCauseSensor(BlackboxEntity, SensorEntity):
    """Why the node last dropped off, as far as it can be known."""

    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options = [cause.value for cause in Cause]

    def __init__(self, manager: BlackboxManager, node: Node) -> None:
        super().__init__(manager, node, "last_cause")

    @property
    def native_value(self) -> str | None:
        outage = self._node.journal.last_outage
        return None if outage is None or outage.cause is None else outage.cause.value
