"""The recorder, driven through a fake API client."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import Any

import pytest

pytest.importorskip("aioesphomeapi")

from aioesphomeapi import (
    APIConnectionError,
    LogLevel,
    SensorInfo,
    SensorState,
    SensorStateClass,
    TextSensorInfo,
    TextSensorState,
)

from custom_components.esphome_blackbox.journal import NodeJournal
from custom_components.esphome_blackbox.model import Cause, Outage
from custom_components.esphome_blackbox.recorder import NodeRecorder

T0 = 1_800_000_000.0


class FakeClient:
    """Stands in for aioesphomeapi.APIClient."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        self.args = args
        self.kwargs = kwargs
        self.info = SimpleNamespace(
            name="node",
            friendly_name="Node",
            compilation_time="build-1",
            esphome_version="2026.12.0",
            has_deep_sleep=False,
        )
        self.entities: list[Any] = []
        self.fail_device_info = False
        self.on_log: Any = None
        self.log_level: Any = None
        self.on_state: Any = None
        self.disconnects = 0

    async def device_info(self) -> Any:
        if self.fail_device_info:
            raise APIConnectionError("gone")
        return self.info

    async def list_entities_services(self) -> tuple[list[Any], list[Any]]:
        return self.entities, []

    def subscribe_logs(self, on_log: Any, log_level: Any = None, dump_config: Any = None) -> Any:
        self.on_log, self.log_level = on_log, log_level
        return lambda: None

    def subscribe_states(self, on_state: Any) -> None:
        self.on_state = on_state

    async def disconnect(self, force: bool = False) -> None:
        self.disconnects += 1


class FakeLogic:
    """Stands in for aioesphomeapi.ReconnectLogic."""

    def __init__(self, **kwargs: Any) -> None:
        self.kwargs = kwargs
        self.started = self.stopped = False

    async def start(self) -> None:
        self.started = True

    async def stop(self) -> None:
        self.stopped = True


class Rig:
    def __init__(self, **kwargs: Any) -> None:
        self.now = T0
        self.outages: list[Outage] = []
        self.changes = 0
        self.journal = NodeJournal("Node")
        self.recorder = NodeRecorder(
            journal=self.journal,
            host="node.local",
            noise_psk="key",
            on_outage=self.outages.append,
            on_change=self._changed,
            clock=lambda: self.now,
            client_factory=FakeClient,
            reconnect_factory=FakeLogic,
            **kwargs,
        )
        self.client: FakeClient = self.recorder._client
        self.logic: FakeLogic = self.recorder._logic

    def _changed(self) -> None:
        self.changes += 1

    async def connect(self) -> None:
        await self.logic.kwargs["on_connect"]()

    async def disconnect(self, expected: bool = False) -> None:
        await self.logic.kwargs["on_disconnect"](expected)


def uptime_info() -> SensorInfo:
    return SensorInfo(
        key=11,
        object_id="uptime",
        name="Uptime",
        icon="mdi:timer-outline",
        unit_of_measurement="s",
        state_class=SensorStateClass.TOTAL_INCREASING,
    )


async def test_client_is_built_from_the_entry_and_only_listens() -> None:
    rig = Rig(log_level="info")
    assert rig.client.args[:2] == ("node.local", 6053)
    assert rig.client.kwargs["noise_psk"] == "key"
    await rig.recorder.start()
    assert rig.logic.started
    await rig.connect()
    assert rig.client.log_level == LogLevel.LOG_LEVEL_INFO
    # No uptime, no reset reason: no state subscription at all.
    assert rig.client.on_state is None
    assert rig.journal.connected and rig.journal.compilation_time == "build-1"


async def test_lines_before_an_outage_reach_the_callback() -> None:
    rig = Rig()
    await rig.connect()
    rig.client.on_log(SimpleNamespace(level=2, message=b"[W][wifi:1]: going down"))
    rig.now = T0 + 10
    await rig.disconnect()
    assert rig.outages == []
    rig.now = T0 + 25
    await rig.connect()

    assert len(rig.outages) == 1
    outage = rig.outages[0]
    assert outage.cause is Cause.UNKNOWN and outage.duration == 15
    assert [line.text for line in outage.lines] == ["[W][wifi:1]: going down"]


async def test_uptime_and_reset_reason_are_read_when_present() -> None:
    rig = Rig()
    rig.client.entities = [
        uptime_info(),
        TextSensorInfo(key=12, object_id="reset_reason", name="Reset Reason", icon="mdi:restart"),
        SensorInfo(key=13, object_id="temperature", unit_of_measurement="°C"),
    ]
    await rig.connect()
    assert rig.client.on_state is not None
    rig.client.on_state(SensorState(key=13, state=21.0))  # ignored
    rig.client.on_state(SensorState(key=11, state=5000.0))
    rig.client.on_state(TextSensorState(key=12, state="power-on event"))

    rig.now = T0 + 100
    await rig.disconnect()
    rig.now = T0 + 110
    await rig.connect()
    rig.client.on_state(SensorState(key=11, state=0.0, missing_state=True))
    assert rig.outages == []  # restart confirmed, waiting for the reason
    rig.client.on_state(TextSensorState(key=12, state="exception/panic"))

    assert len(rig.outages) == 1
    outage = rig.outages[0]
    assert outage.cause is Cause.UNEXPECTED_RESTART
    assert outage.reset_reason == "exception/panic"


async def test_silent_uptime_is_closed_by_the_timer() -> None:
    rig = Rig()
    rig.journal._grace = 0.05
    rig.client.entities = [uptime_info()]
    await rig.connect()
    rig.client.on_state(SensorState(key=11, state=5000.0))
    rig.now = T0 + 100
    await rig.disconnect()
    rig.now = T0 + 110
    await rig.connect()
    assert rig.outages == []
    rig.now = T0 + 111
    await asyncio.sleep(0.3)
    assert [o.cause for o in rig.outages] == [Cause.UNKNOWN]


async def test_stopping_is_not_an_outage() -> None:
    rig = Rig()
    await rig.connect()
    await rig.recorder.stop()
    await rig.disconnect(expected=True)
    assert rig.logic.stopped and rig.client.disconnects == 1
    assert rig.journal.away_since is None and rig.outages == []


async def test_sleeping_node_is_left_alone() -> None:
    rig = Rig()
    rig.client.info.has_deep_sleep = True
    await rig.connect()
    await asyncio.sleep(0)
    await asyncio.sleep(0)
    assert rig.recorder.deep_sleep and rig.logic.stopped
    await rig.disconnect()
    assert rig.journal.away_since is None and not rig.journal.ever_connected


async def test_failure_while_setting_up_a_connection_records_nothing() -> None:
    rig = Rig()
    rig.client.fail_device_info = True
    await rig.connect()
    assert rig.client.disconnects == 1 and rig.recorder.last_error == "gone"
    # The disconnection the recorder caused itself is swallowed.
    await rig.disconnect(expected=True)
    assert not rig.journal.ever_connected and rig.outages == []


async def test_wifi_signal_alone_is_enough_to_read_states() -> None:
    rig = Rig()
    rig.client.entities = [
        SensorInfo(
            key=21,
            object_id="signal_wi-fi",
            name="Signal Wi-Fi",
            device_class="signal_strength",
            unit_of_measurement="dBm",
        )
    ]
    await rig.connect()
    assert rig.client.on_state is not None
    rig.client.on_state(SensorState(key=21, state=-84.0))
    await rig.disconnect()
    rig.now = T0 + 5
    await rig.connect()
    assert rig.outages[0].wifi_signal == -84.0
