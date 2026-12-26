"""Base entity: shown on the node's existing ESPHome device."""

from __future__ import annotations

from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity import Entity

from .const import signal_node_update
from .manager import BlackboxManager, Node


def find_esphome_device(hass: HomeAssistant, node: Node) -> dr.DeviceEntry | None:
    """The device the ESPHome integration created for this node, if any."""
    registry = dr.async_get(hass)
    connection = (dr.CONNECTION_NETWORK_MAC, node.mac)
    # Since Home Assistant 2026.10 a device belongs to one config entry and a
    # connection is only unique within it, so the lookup names the entry.
    by_connection = getattr(registry, "async_get_device_by_connection", None)
    if by_connection is not None:
        return by_connection(connection, node.esphome_entry_id)
    return registry.async_get_device(connections={connection})


class BlackboxEntity(Entity):
    """An entity that describes one node's outages."""

    _attr_has_entity_name = True
    _attr_should_poll = False
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, manager: BlackboxManager, node: Node, key: str) -> None:
        self._manager = manager
        self._node = node
        self._attr_unique_id = f"{node.mac}_{key}"
        self._attr_translation_key = key
        # Linked to the ESPHome device without claiming it: the entities show
        # on the node's page, and the device stays the ESPHome integration's.
        self.device_entry = find_esphome_device(manager.hass, node)

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self.async_on_remove(
            async_dispatcher_connect(
                self.hass, signal_node_update(self._node.mac), self._handle_update
            )
        )

    @callback
    def _handle_update(self) -> None:
        self.async_write_ha_state()
