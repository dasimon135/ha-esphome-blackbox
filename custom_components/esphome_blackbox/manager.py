"""Home Assistant side: one recorder per ESPHome node, persistence, Repairs."""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from homeassistant.components import zeroconf
from homeassistant.config_entries import (
    SIGNAL_CONFIG_ENTRY_CHANGED,
    ConfigEntry,
    ConfigEntryChange,
)
from homeassistant.const import CONF_HOST, CONF_PASSWORD, CONF_PORT, EVENT_HOMEASSISTANT_STOP
from homeassistant.core import CALLBACK_TYPE, Event, HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.device_registry import format_mac
from homeassistant.helpers.dispatcher import async_dispatcher_connect, async_dispatcher_send
from homeassistant.helpers.event import async_call_later, async_track_time_interval
from homeassistant.helpers.storage import Store

from .const import (
    CONF_EXCLUDED,
    CONF_LOG_LEVEL,
    CONF_THRESHOLD,
    CONF_WINDOW_MINUTES,
    DEFAULT_LOG_LEVEL,
    DEFAULT_THRESHOLD,
    DEFAULT_WINDOW_MINUTES,
    DOMAIN,
    ESPHOME_DOMAIN,
    SAVE_DELAY_SECONDS,
    SIGNAL_NODE_ADDED,
    STORAGE_KEY,
    STORAGE_VERSION,
    TICK_MINUTES,
    TOGETHER_SECONDS,
    signal_node_outage,
    signal_node_update,
)
from .journal import NodeJournal
from .model import Outage, group_together
from .recorder import NodeRecorder

_LOGGER = logging.getLogger(__name__)

# Key of the encryption key in an ESPHome config entry (the ESPHome
# integration's CONF_NOISE_PSK). Read only; never stored or logged here.
CONF_NOISE_PSK = "noise_psk"


@dataclass(slots=True)
class Node:
    """One followed ESPHome node."""

    mac: str
    esphome_entry_id: str
    journal: NodeJournal
    recorder: NodeRecorder
    # What the recorder was built from, to notice a changed address or key.
    connection: tuple[Any, ...]


def format_age(seconds: float) -> str:
    """A duration in units that read the same in every language."""
    total = int(seconds)
    if total < 60:
        return f"{total} s"
    if total < 3600:
        return f"{total // 60} min"
    if total < 86400:
        return f"{total // 3600} h {total % 3600 // 60:02d}"
    return f"{total // 86400} d {total % 86400 // 3600} h"


def _connection(entry: ConfigEntry) -> tuple[Any, ...]:
    data = entry.data
    return (
        data.get(CONF_HOST),
        data.get(CONF_PORT, 6053),
        data.get(CONF_PASSWORD) or None,
        data.get(CONF_NOISE_PSK) or None,
    )


class BlackboxManager:
    """Owns the recorders and everything they produce."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self.hass = hass
        self.entry = entry
        self.nodes: dict[str, Node] = {}
        self._store: Store[dict[str, Any]] = Store(hass, STORAGE_VERSION, STORAGE_KEY)
        self._saved: dict[str, Any] = {}
        self._zeroconf: Any = None
        self._unsubs: list[CALLBACK_TYPE] = []
        self._unsub_ha_stop: CALLBACK_TYPE | None = None
        self._cancel_save: CALLBACK_TYPE | None = None
        self._stopped = False

    # ----- options --------------------------------------------------------

    @property
    def log_level(self) -> str:
        return self.entry.options.get(CONF_LOG_LEVEL, DEFAULT_LOG_LEVEL)

    @property
    def threshold(self) -> int:
        return int(self.entry.options.get(CONF_THRESHOLD, DEFAULT_THRESHOLD))

    @property
    def window_seconds(self) -> float:
        minutes = self.entry.options.get(CONF_WINDOW_MINUTES, DEFAULT_WINDOW_MINUTES)
        return float(minutes) * 60.0

    # ----- life cycle -----------------------------------------------------

    async def async_start(self) -> None:
        stored = await self._store.async_load()
        self._saved = (stored or {}).get("nodes", {})
        self._zeroconf = await zeroconf.async_get_instance(self.hass)
        await self._async_sync_nodes()
        self._unsubs.append(
            async_dispatcher_connect(
                self.hass, SIGNAL_CONFIG_ENTRY_CHANGED, self._async_entry_changed
            )
        )
        self._unsubs.append(
            async_track_time_interval(
                self.hass, self._async_tick, timedelta(minutes=TICK_MINUTES)
            )
        )
        self._unsub_ha_stop = self.hass.bus.async_listen_once(
            EVENT_HOMEASSISTANT_STOP, self._async_ha_stop
        )

    async def async_stop(self) -> None:
        """Stop every recorder and write the journals."""
        if self._stopped:
            return
        self._stopped = True
        for unsub in self._unsubs:
            unsub()
        self._unsubs.clear()
        if self._unsub_ha_stop is not None:
            self._unsub_ha_stop()
            self._unsub_ha_stop = None
        if self._cancel_save is not None:
            self._cancel_save()
            self._cancel_save = None
        for node in self.nodes.values():
            await node.recorder.stop()
        await self._store.async_save(self._data_to_save())

    async def _async_ha_stop(self, _event: Event) -> None:
        # Home Assistant going down drops every connection: stop first, so
        # none of those disconnections is recorded as an outage.
        self._unsub_ha_stop = None  # a fired one-shot listener is already gone
        await self.async_stop()

    # ----- following the ESPHome config entries ---------------------------

    def _wanted(self) -> dict[str, ConfigEntry]:
        excluded = set(self.entry.options.get(CONF_EXCLUDED, []))
        wanted: dict[str, ConfigEntry] = {}
        for entry in self.hass.config_entries.async_entries(ESPHOME_DOMAIN):
            if entry.disabled_by is not None or entry.entry_id in excluded:
                continue
            if not entry.unique_id or not entry.data.get(CONF_HOST):
                continue
            wanted[format_mac(entry.unique_id)] = entry
        return wanted

    async def _async_sync_nodes(self) -> None:
        wanted = self._wanted()
        for mac in [mac for mac in self.nodes if mac not in wanted]:
            await self._async_remove_node(mac)
        for mac, entry in wanted.items():
            node = self.nodes.get(mac)
            if node is not None and node.connection == _connection(entry):
                continue
            if node is not None:
                # Address or key changed: same journal, new recorder.
                await node.recorder.stop()
            await self._async_add_node(mac, entry, node.journal if node else None)

    async def _async_add_node(
        self, mac: str, entry: ConfigEntry, journal: NodeJournal | None
    ) -> None:
        is_new = journal is None
        if journal is None:
            journal = NodeJournal(entry.title)
            if mac in self._saved:
                journal.restore(self._saved[mac])
        journal.name = entry.title
        host, port, password, noise_psk = _connection(entry)
        recorder = NodeRecorder(
            journal=journal,
            host=host,
            port=port,
            password=password,
            noise_psk=noise_psk,
            log_level=self.log_level,
            zeroconf_instance=self._zeroconf,
            on_outage=lambda outage, mac=mac: self._on_outage(mac, outage),
            on_change=lambda mac=mac: self._on_change(mac),
        )
        self.nodes[mac] = Node(mac, entry.entry_id, journal, recorder, _connection(entry))
        await recorder.start()
        if is_new:
            async_dispatcher_send(self.hass, SIGNAL_NODE_ADDED, mac)

    async def _async_remove_node(self, mac: str) -> None:
        node = self.nodes.pop(mac)
        await node.recorder.stop()
        self._saved[mac] = node.journal.as_dict()
        ir.async_delete_issue(self.hass, DOMAIN, f"unstable_{mac}")
        registry = er.async_get(self.hass)
        for entity in er.async_entries_for_config_entry(registry, self.entry.entry_id):
            if entity.unique_id.startswith(f"{mac}_"):
                registry.async_remove(entity.entity_id)

    async def _async_entry_changed(self, change: ConfigEntryChange, entry: ConfigEntry) -> None:
        if entry.domain != ESPHOME_DOMAIN or self._stopped:
            return
        await self._async_sync_nodes()

    # ----- what the recorders report --------------------------------------

    @callback
    def _on_change(self, mac: str) -> None:
        async_dispatcher_send(self.hass, signal_node_update(mac))

    @callback
    def _on_outage(self, mac: str, outage: Outage) -> None:
        node = self.nodes.get(mac)
        if node is None:
            return
        _LOGGER.debug(
            "%s was away for %.0f s (%s)", node.journal.name, outage.duration or 0, outage.cause
        )
        # Before the event fires, so that it carries the other nodes' names.
        others = [n for n in self.nodes.values() if n is not node]
        if group_together(
            node.journal.name,
            outage,
            [(n.journal.name, n.journal.all_outages) for n in others],
            TOGETHER_SECONDS,
        ):
            for other in others:
                async_dispatcher_send(self.hass, signal_node_update(other.mac))
        async_dispatcher_send(self.hass, signal_node_outage(mac), outage)
        self._update_issue(node)
        self._schedule_save()

    @callback
    def _async_tick(self, _now: datetime) -> None:
        now = time.time()
        for node in self.nodes.values():
            node.journal.tick(now)
            self._update_issue(node)
            async_dispatcher_send(self.hass, signal_node_update(node.mac))

    # ----- Repairs --------------------------------------------------------

    @callback
    def _update_issue(self, node: Node) -> None:
        journal = node.journal
        issue_id = f"unstable_{node.mac}"
        now = time.time()
        if not journal.is_unstable(now, self.threshold, self.window_seconds):
            ir.async_delete_issue(self.hass, DOMAIN, issue_id)
            return
        last = journal.last_outage
        last_line = last.lines[-1].text if last and last.lines else "-"
        age = last.last_line_age if last else None
        ir.async_create_issue(
            self.hass,
            DOMAIN,
            issue_id,
            is_fixable=False,
            is_persistent=False,
            severity=ir.IssueSeverity.WARNING,
            translation_key="unstable" if journal.uptime else "unstable_no_uptime",
            translation_placeholders={
                "name": journal.name,
                "count": str(
                    journal.count_since(now, self.window_seconds, suffered_only=True)
                ),
                "minutes": str(int(self.window_seconds // 60)),
                "last_line": last_line[:200],
                "line_age": "-" if age is None else format_age(age),
            },
        )

    # ----- persistence ----------------------------------------------------

    def _data_to_save(self) -> dict[str, Any]:
        nodes = dict(self._saved)
        for mac, node in self.nodes.items():
            nodes[mac] = node.journal.as_dict()
        return {"nodes": nodes}

    @callback
    def _schedule_save(self) -> None:
        # One pending write at a time: a node that flaps must not push the
        # write back forever, nor rewrite the file on every outage.
        if self._cancel_save is not None or self._stopped:
            return

        async def _save(_now: datetime) -> None:
            self._cancel_save = None
            await self._store.async_save(self._data_to_save())

        self._cancel_save = async_call_later(self.hass, SAVE_DELAY_SECONDS, _save)
