"""Serve the card from the integration and register it as a dashboard resource.

HACS copies this integration's directory and nothing else, so the card lives
inside it. In storage-mode dashboards (the default) the resource is registered
as well; YAML-mode dashboards own their resource list, so it is left alone.
"""

from __future__ import annotations

import hashlib
import logging
from pathlib import Path
from typing import Any

from homeassistant.components.http import StaticPathConfig
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EVENT_HOMEASSISTANT_STARTED
from homeassistant.core import CoreState, Event, HomeAssistant

_LOGGER = logging.getLogger(__name__)

URL_BASE = "/esphome_blackbox"
CARD_FILENAME = "esphome-blackbox-card.js"
# A directory without Python files: all of it is served over HTTP.
CARD_DIR = Path(__file__).parent / "www"
CARD_URL = f"{URL_BASE}/{CARD_FILENAME}"


def card_fingerprint() -> str:
    """Digest of the card file, used as the cache key of its URL.

    The file is served with a long max-age, so its URL has to change whenever
    its content does.
    """
    return hashlib.sha256((CARD_DIR / CARD_FILENAME).read_bytes()).hexdigest()[:12]


async def async_setup_card(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Serve the card now, register it once the dashboards are up."""
    fingerprint = await hass.async_add_executor_job(card_fingerprint)
    url = f"{CARD_URL}?v={fingerprint}"
    try:
        await hass.http.async_register_static_paths([StaticPathConfig(URL_BASE, CARD_DIR, True)])
    except RuntimeError:
        # Already served: the entry is being reloaded.
        _LOGGER.debug("%s is already served", URL_BASE)

    if hass.state is CoreState.running:
        await async_register_resource(hass, url)
        return

    async def _started(_event: Event) -> None:
        await async_register_resource(hass, url)

    entry.async_on_unload(hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STARTED, _started))


async def async_register_resource(hass: HomeAssistant, url: str) -> None:
    """Create or refresh the resource. Never raises: the card is optional."""
    lovelace: Any = hass.data.get("lovelace")
    mode = getattr(lovelace, "resource_mode", getattr(lovelace, "mode", "yaml"))
    resources = getattr(lovelace, "resources", None)
    if mode != "storage" or resources is None:
        _LOGGER.debug("Dashboard resources are not ours to write (%s)", mode)
        return
    try:
        if not getattr(resources, "loaded", True):
            # Listing an unread collection reports it empty.
            await resources.async_load()
            resources.loaded = True
        data = {"res_type": "module", "url": url}
        for item in resources.async_items() or []:
            if str(item.get("url", "")).split("?", 1)[0] == CARD_URL:
                if item["url"] != url:
                    await resources.async_update_item(item["id"], data)
                return
        await resources.async_create_item(data)
    except Exception:
        _LOGGER.warning(
            "Could not register the card; add %s as a dashboard resource to use it",
            url,
            exc_info=True,
        )
