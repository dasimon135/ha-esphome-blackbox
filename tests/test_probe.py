"""Recognising the optional uptime and reset-reason sensors."""

from __future__ import annotations

import math

from custom_components.esphome_blackbox.probe import (
    MIN_MARGIN,
    SensorMeta,
    find_reset_reason,
    find_uptime,
    find_wifi_signal,
)


def test_default_uptime_sensor_is_found_whatever_its_name() -> None:
    sensors = [
        SensorMeta(key=1, object_id="wifi_signal", unit="dBm"),
        SensorMeta(
            key=2,
            object_id="duree_de_fonctionnement",
            name="Durée de fonctionnement",
            icon="mdi:timer-outline",
            unit="s",
            state_class="total_increasing",
        ),
    ]
    source = find_uptime(sensors)
    assert source is not None and source.key == 2 and not source.is_timestamp
    assert source.boot_time(1000.0, 400.0) == 600.0
    assert source.margin == MIN_MARGIN


def test_renamed_icon_is_found_by_name_and_unit_is_honoured() -> None:
    source = find_uptime(
        [SensorMeta(key=7, object_id="uptime", icon="mdi:clock", unit="h", accuracy_decimals=2)]
    )
    assert source is not None
    assert source.boot_time(10_000.0, 2.0) == 10_000.0 - 7200.0
    # Two decimals of an hour is a 36 s step: the margin must exceed it.
    assert source.margin == 72.0


def test_timestamp_flavour_wins_and_is_exact() -> None:
    source = find_uptime(
        [
            SensorMeta(key=1, object_id="uptime_s", unit="s"),
            SensorMeta(key=2, object_id="boot", device_class="timestamp", icon="mdi:timer-outline"),
        ]
    )
    assert source is not None and source.key == 2 and source.is_timestamp
    assert source.boot_time(5000.0, 4000.0) == 4000.0


def test_unusable_values_give_no_boot_time() -> None:
    source = find_uptime([SensorMeta(key=1, object_id="uptime", unit="s")])
    assert source is not None
    assert source.boot_time(1000.0, math.nan) is None
    assert source.boot_time(1000.0, -1.0) is None


def test_no_uptime_among_ordinary_sensors() -> None:
    assert find_uptime([SensorMeta(key=1, object_id="temperature", unit="°C")]) is None
    # A timestamp that is not an uptime (a last-seen time, say) is left alone.
    assert find_uptime([SensorMeta(key=2, object_id="last_seen", device_class="timestamp")]) is None
    # A unit this cannot convert is left alone, even when named uptime.
    assert find_uptime([SensorMeta(key=3, object_id="uptime", unit="weeks")]) is None


def test_reset_reason_by_name_then_by_icon() -> None:
    by_icon = SensorMeta(key=1, object_id="raison", icon="mdi:restart")
    by_name = SensorMeta(key=2, object_id="reset_reason", name="Reset Reason")
    other = SensorMeta(key=3, object_id="version", icon="mdi:chip")
    assert find_reset_reason([other, by_icon, by_name]) == 2
    assert find_reset_reason([other, by_icon]) == 1
    assert find_reset_reason([other]) is None


def test_wifi_signal_is_the_nodes_own_and_in_dbm() -> None:
    def signal(key: int, object_id: str, name: str, unit: str = "dBm") -> SensorMeta:
        return SensorMeta(
            key=key, object_id=object_id, name=name, unit=unit, device_class="signal_strength"
        )

    # A Bluetooth device relayed by the node has the same class and unit.
    bluetooth = signal(1, "plant_rssi", "Plant RSSI")
    percent = signal(2, "wifi_percent", "WiFi Percent", unit="%")
    assert find_wifi_signal([bluetooth, percent]) is None
    assert find_wifi_signal([bluetooth, percent, signal(3, "signal_wi-fi", "Signal Wi-Fi")]) == 3
