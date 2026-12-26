"""The outage record. Pure Python: no Home Assistant, no aioesphomeapi."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any


class Cause(StrEnum):
    """Why a node dropped off, as far as it can be known."""

    FIRMWARE_UPDATE = "firmware_update"
    RESTART = "restart"
    UNEXPECTED_RESTART = "unexpected_restart"
    NETWORK = "network"
    UNKNOWN = "unknown"


class Reboot(StrEnum):
    """Whether the node restarted during an outage."""

    CONFIRMED = "confirmed"
    EXCLUDED = "excluded"
    UNKNOWN = "unknown"


# Causes the node did not choose: these count towards "unstable".
SUFFERED = frozenset({Cause.UNEXPECTED_RESTART, Cause.NETWORK, Cause.UNKNOWN})


def classify(announced: bool, firmware_changed: bool, reboot: Reboot) -> Cause:
    """Name the cause of a closed outage."""
    if firmware_changed:
        return Cause.FIRMWARE_UPDATE
    if reboot is Reboot.CONFIRMED:
        return Cause.RESTART if announced else Cause.UNEXPECTED_RESTART
    if reboot is Reboot.EXCLUDED:
        return Cause.NETWORK
    # A node sends a disconnect request when it shuts down in an orderly way,
    # so an announced outage with nothing to contradict it is a restart.
    return Cause.RESTART if announced else Cause.UNKNOWN


@dataclass(slots=True)
class Line:
    """One log line as the node sent it."""

    ts: float
    level: int
    text: str

    def as_list(self) -> list[Any]:
        return [round(self.ts, 3), self.level, self.text]

    @classmethod
    def from_list(cls, raw: list[Any]) -> Line:
        return cls(float(raw[0]), int(raw[1]), str(raw[2]))


@dataclass(slots=True)
class Outage:
    """One disconnection of a node, from loss to resolution."""

    start: float
    announced: bool
    lines: list[Line] = field(default_factory=list)
    end: float | None = None
    firmware_changed: bool = False
    reboot: Reboot = Reboot.UNKNOWN
    reset_reason: str | None = None
    cause: Cause | None = None

    @property
    def duration(self) -> float | None:
        """Seconds without the node, None while it is still away."""
        return None if self.end is None else max(0.0, self.end - self.start)

    @property
    def suffered(self) -> bool:
        return self.cause in SUFFERED

    def as_dict(self) -> dict[str, Any]:
        return {
            "start": round(self.start, 3),
            "end": None if self.end is None else round(self.end, 3),
            "announced": self.announced,
            "firmware_changed": self.firmware_changed,
            "reboot": self.reboot.value,
            "reset_reason": self.reset_reason,
            "cause": None if self.cause is None else self.cause.value,
            "lines": [line.as_list() for line in self.lines],
        }

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> Outage:
        cause = raw.get("cause")
        return cls(
            start=float(raw["start"]),
            announced=bool(raw.get("announced", False)),
            lines=[Line.from_list(item) for item in raw.get("lines", [])],
            end=None if raw.get("end") is None else float(raw["end"]),
            firmware_changed=bool(raw.get("firmware_changed", False)),
            reboot=Reboot(raw.get("reboot", Reboot.UNKNOWN.value)),
            reset_reason=raw.get("reset_reason"),
            cause=None if cause is None else Cause(cause),
        )
