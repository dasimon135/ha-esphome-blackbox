"""One recorder per node: a second native API client that only listens.

No Home Assistant import here, so the recorder can also be run from a plain
script against real nodes (see scripts/live_capture.py).

It sends nothing to the node except its subscriptions. It subscribes to logs
always, and to states only when the node has an uptime, reset-reason or Wi-Fi
signal sensor to read.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import time
from collections.abc import Callable
from typing import Any

from aioesphomeapi import (
    APIClient,
    APIConnectionError,
    LogLevel,
    ReconnectLogic,
    SensorInfo,
    SensorState,
    TextSensorInfo,
    TextSensorState,
)

from .journal import NodeJournal
from .model import Outage
from .probe import SensorMeta, find_reset_reason, find_uptime, find_wifi_signal

_LOGGER = logging.getLogger(__name__)

CLIENT_INFO = "esphome-blackbox"

LOG_LEVEL_BY_NAME: dict[str, LogLevel] = {
    "error": LogLevel.LOG_LEVEL_ERROR,
    "warn": LogLevel.LOG_LEVEL_WARN,
    "info": LogLevel.LOG_LEVEL_INFO,
    "debug": LogLevel.LOG_LEVEL_DEBUG,
}


def _enum_name(value: Any) -> str:
    """Lower-case name of an aioesphomeapi enum value, '' for none."""
    name = getattr(value, "name", None)
    if not name or name == "NONE":
        return ""
    return str(name).lower()


def _meta(info: SensorInfo | TextSensorInfo) -> SensorMeta:
    return SensorMeta(
        key=info.key,
        object_id=info.object_id or "",
        name=info.name or "",
        icon=info.icon or "",
        device_class=info.device_class or "",
        unit=getattr(info, "unit_of_measurement", "") or "",
        state_class=_enum_name(getattr(info, "state_class", None)),
        accuracy_decimals=int(getattr(info, "accuracy_decimals", 0) or 0),
    )


class NodeRecorder:
    """Listens to one node and feeds its journal."""

    def __init__(
        self,
        *,
        journal: NodeJournal,
        host: str,
        port: int = 6053,
        password: str | None = None,
        noise_psk: str | None = None,
        log_level: str = "warn",
        zeroconf_instance: Any = None,
        on_outage: Callable[[Outage], None] | None = None,
        on_change: Callable[[], None] | None = None,
        clock: Callable[[], float] = time.time,
        client_factory: Callable[..., Any] = APIClient,
        reconnect_factory: Callable[..., Any] = ReconnectLogic,
    ) -> None:
        self.journal = journal
        self.host = host
        self.port = port
        self.log_level = log_level
        self.deep_sleep = False
        self.last_error: str | None = None
        self._on_outage = on_outage
        self._on_change = on_change
        self._clock = clock
        self._stopping = False
        self._own_disconnect = False
        self._reset_key: int | None = None
        self._wifi_key: int | None = None
        self._timer: asyncio.TimerHandle | None = None
        self._stop_task: asyncio.Task[None] | None = None
        self._client = client_factory(
            host,
            port,
            password or None,
            client_info=CLIENT_INFO,
            noise_psk=noise_psk or None,
            zeroconf_instance=zeroconf_instance,
        )
        self._logic = reconnect_factory(
            client=self._client,
            on_connect=self._on_connect,
            on_disconnect=self._on_disconnect,
            zeroconf_instance=zeroconf_instance,
            name=journal.name or host,
            on_connect_error=self._on_connect_error,
        )

    async def start(self) -> None:
        await self._logic.start()

    async def stop(self) -> None:
        """Stop listening. The disconnection this causes is not an outage."""
        self._stopping = True
        self._cancel_timer()
        await self._logic.stop()
        with contextlib.suppress(APIConnectionError):
            await self._client.disconnect()

    # ----- connection callbacks -------------------------------------------

    async def _on_connect(self) -> None:
        if self._stopping:
            return
        try:
            info = await self._client.device_info()
            if info.has_deep_sleep:
                # A node that sleeps drops off on purpose: nothing to record.
                self.deep_sleep = True
                _LOGGER.debug("%s sleeps by design, not recorded", self.journal.name)
                self._stopping = True
                # Not awaited here: stop() waits on the reconnect logic, which
                # is the caller of this very callback.
                self._stop_task = asyncio.get_running_loop().create_task(self.stop())
                self._changed()
                return
            entities, _ = await self._client.list_entities_services()
        except APIConnectionError as err:
            self.last_error = str(err)
            self._own_disconnect = True
            await self._client.disconnect()
            return

        self.last_error = None
        journal = self.journal
        if not journal.name:
            journal.name = info.friendly_name or info.name
        now = self._clock()
        journal.on_connect(now, info.compilation_time, info.esphome_version)

        sensors = [_meta(e) for e in entities if isinstance(e, SensorInfo)]
        uptime = find_uptime(sensors)
        self._wifi_key = find_wifi_signal(sensors)
        self._reset_key = find_reset_reason(
            [_meta(e) for e in entities if isinstance(e, TextSensorInfo)]
        )
        self._emit(journal.on_sources(now, uptime, self._reset_key is not None))

        self._client.subscribe_logs(
            self._on_log,
            log_level=LOG_LEVEL_BY_NAME.get(self.log_level, LogLevel.LOG_LEVEL_WARN),
        )
        if (
            uptime is not None
            or self._reset_key is not None
            or self._wifi_key is not None
        ):
            self._client.subscribe_states(self._on_state)
        self._arm_timer()
        self._changed()

    async def _on_disconnect(self, expected_disconnect: bool) -> None:
        if self._stopping:
            return
        if self._own_disconnect:
            self._own_disconnect = False
            return
        self._cancel_timer()
        self._emit(self.journal.on_disconnect(self._clock(), expected_disconnect))
        self._changed()

    async def _on_connect_error(self, err: Exception) -> None:
        self.last_error = f"{type(err).__name__}: {err}"

    # ----- subscriptions --------------------------------------------------

    def _on_log(self, msg: Any) -> None:
        self.journal.on_log(self._clock(), int(msg.level), msg.message)

    def _on_state(self, state: Any) -> None:
        journal = self.journal
        source = journal.uptime
        closed: Outage | None = None
        if isinstance(state, SensorState):
            if state.key == self._wifi_key:
                journal.on_wifi_signal(state.state, state.missing_state)
                return
            if source is None or state.key != source.key:
                return
            closed = journal.on_uptime(self._clock(), state.state, state.missing_state)
        elif isinstance(state, TextSensorState):
            if state.key != self._reset_key or state.missing_state:
                return
            closed = journal.on_reset_reason(self._clock(), state.state)
        else:
            return
        self._emit(closed)
        self._arm_timer()

    # ----- timer for the end of the resolution wait -----------------------

    def _arm_timer(self) -> None:
        self._cancel_timer()
        deadline = self.journal.deadline
        if deadline is None:
            return
        delay = max(0.0, deadline - self._clock()) + 0.05
        self._timer = asyncio.get_running_loop().call_later(delay, self._on_timer)

    def _cancel_timer(self) -> None:
        if self._timer is not None:
            self._timer.cancel()
            self._timer = None

    def _on_timer(self) -> None:
        self._timer = None
        self._emit(self.journal.tick(self._clock()))
        self._arm_timer()

    # ----- outwards -------------------------------------------------------

    def _emit(self, outage: Outage | None) -> None:
        if outage is None:
            return
        if self._on_outage is not None:
            self._on_outage(outage)
        self._changed()

    def _changed(self) -> None:
        if self._on_change is not None:
            self._on_change()
