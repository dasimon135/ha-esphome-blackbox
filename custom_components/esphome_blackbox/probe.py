"""Find the optional sensors a node may expose. Pure Python.

ESPHome does not tell an API client which component an entity comes from, so
the uptime and reset-reason sensors are recognised by the defaults their
components give them (icon, device class, state class) or by their name.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass

# Defaults set by esphome/components/uptime and esphome/components/debug.
ICON_TIMER = "mdi:timer-outline"
ICON_RESTART = "mdi:restart"

_UNIT_SECONDS = {
    "ms": 0.001,
    "s": 1.0,
    "sec": 1.0,
    "min": 60.0,
    "h": 3600.0,
    "d": 86400.0,
}

_UPTIME_NAME = re.compile(r"uptime|up.?time", re.IGNORECASE)
_WIFI_NAME = re.compile(r"wi.?fi|wlan", re.IGNORECASE)
_RESET_NAME = re.compile(r"reset.?reason|reboot.?reason|restart.?reason", re.IGNORECASE)

# Smallest margin, in seconds, by which a boot estimate must move forward to
# be read as a restart. Covers the sensor's one-second resolution, the
# publish latency and clock jitter.
MIN_MARGIN = 20.0


@dataclass(frozen=True, slots=True)
class SensorMeta:
    """What the probe needs to know about one sensor entity."""

    key: int
    object_id: str = ""
    name: str = ""
    icon: str = ""
    device_class: str = ""
    unit: str = ""
    state_class: str = ""
    accuracy_decimals: int = 0


@dataclass(frozen=True, slots=True)
class UptimeSource:
    """An uptime sensor and how to turn its value into a boot time."""

    key: int
    # True: the value is the boot time itself (epoch seconds).
    # False: the value is a duration since boot, in `unit_seconds` units.
    is_timestamp: bool
    unit_seconds: float = 1.0
    margin: float = MIN_MARGIN

    def boot_time(self, now: float, value: float) -> float | None:
        """Estimated boot time (epoch seconds), None if the value is unusable."""
        if value is None or math.isnan(value) or math.isinf(value):
            return None
        if self.is_timestamp:
            return value if value > 0 else None
        if value < 0:
            return None
        return now - value * self.unit_seconds


def _named(meta: SensorMeta, pattern: re.Pattern[str]) -> bool:
    return bool(pattern.search(meta.object_id) or pattern.search(meta.name))


def find_uptime(sensors: list[SensorMeta]) -> UptimeSource | None:
    """Pick the node's uptime sensor, if it has one."""
    for meta in sensors:
        if meta.device_class == "timestamp" and (
            meta.icon == ICON_TIMER or _named(meta, _UPTIME_NAME)
        ):
            return UptimeSource(key=meta.key, is_timestamp=True)
    for meta in sensors:
        unit = _UNIT_SECONDS.get(meta.unit)
        if unit is None:
            continue
        by_default = meta.icon == ICON_TIMER and meta.state_class == "total_increasing"
        if by_default or _named(meta, _UPTIME_NAME):
            # A value shown in hours with two decimals moves in 36 s steps:
            # the margin has to be wider than one step.
            step = unit * 10 ** (-max(0, meta.accuracy_decimals))
            return UptimeSource(
                key=meta.key,
                is_timestamp=False,
                unit_seconds=unit,
                margin=max(MIN_MARGIN, 2 * step),
            )
    return None


def find_wifi_signal(sensors: list[SensorMeta]) -> int | None:
    """Key of the node's own Wi-Fi signal sensor in dBm, if it has one.

    The name has to say Wi-Fi: a Bluetooth device's signal, relayed by the
    node, has the same device class and unit.
    """
    for meta in sensors:
        if (
            meta.device_class == "signal_strength"
            and meta.unit == "dBm"
            and _named(meta, _WIFI_NAME)
        ):
            return meta.key
    return None


def find_reset_reason(text_sensors: list[SensorMeta]) -> int | None:
    """Key of the node's reset-reason text sensor, if it has one."""
    for meta in text_sensors:
        if _named(meta, _RESET_NAME):
            return meta.key
    for meta in text_sensors:
        if meta.icon == ICON_RESTART:
            return meta.key
    return None
