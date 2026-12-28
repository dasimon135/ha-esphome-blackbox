"""ESPHome Blackbox: when a node drops off, what it said just before."""

from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant

from .api import async_register_commands
from .frontend import async_setup_card
from .manager import BlackboxManager

PLATFORMS: list[Platform] = [Platform.EVENT, Platform.SENSOR]

type BlackboxConfigEntry = ConfigEntry[BlackboxManager]


async def async_setup_entry(hass: HomeAssistant, entry: BlackboxConfigEntry) -> bool:
    """Start one recorder per ESPHome node."""
    manager = BlackboxManager(hass, entry)
    entry.runtime_data = manager
    await manager.async_start()
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    async_register_commands(hass)
    await async_setup_card(hass, entry)
    entry.async_on_unload(entry.add_update_listener(_async_options_updated))
    return True


async def async_unload_entry(hass: HomeAssistant, entry: BlackboxConfigEntry) -> bool:
    """Stop the recorders and write the journals."""
    unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unloaded:
        await entry.runtime_data.async_stop()
    return unloaded


async def _async_options_updated(hass: HomeAssistant, entry: BlackboxConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)
