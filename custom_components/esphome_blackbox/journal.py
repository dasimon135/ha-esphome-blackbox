"""Per-node journal: recent lines, outages, restart resolution. Pure Python.

Every method that depends on time takes `now` (epoch seconds), so the whole
state machine can be driven by a test without a clock.

Life of an outage:

    on_disconnect  ->  the node is away; the recent lines are frozen
    on_connect     ->  the node is back; the outage has an end, and is now
                       "resolving": waiting to learn whether it restarted
    on_uptime / on_reset_reason / tick  ->  the outage is closed and returned

Methods that can close an outage return it, or None.
"""

from __future__ import annotations

import math
import re
from collections import deque
from typing import Any

from .const import LINES_KEPT, MAX_OUTAGES, RESOLVE_GRACE_SECONDS, RETENTION_DAYS
from .model import Line, Outage, Reboot, classify
from .probe import UptimeSource

_ANSI = re.compile(r"\x1b\[[0-9;]*m")

# Once a restart is confirmed, how long to wait for the reset-reason sensor,
# which arrives in the same burst of states as the uptime.
REASON_WAIT_SECONDS = 5.0


class NodeJournal:
    """What is known about one node's outages."""

    def __init__(
        self,
        name: str = "",
        *,
        lines_kept: int = LINES_KEPT,
        max_outages: int = MAX_OUTAGES,
        retention_seconds: float = RETENTION_DAYS * 86400.0,
        grace_seconds: float = RESOLVE_GRACE_SECONDS,
    ) -> None:
        self.name = name
        self.compilation_time: str | None = None
        self.esphome_version: str | None = None
        self.outages: list[Outage] = []
        self.connected = False
        self.ever_connected = False
        self.uptime: UptimeSource | None = None
        self.has_reset_reason = False
        self.reset_reason: str | None = None

        self._max_outages = max_outages
        self._retention = retention_seconds
        self._grace = grace_seconds
        self._lines: deque[Line] = deque(maxlen=lines_kept)
        self._open: Outage | None = None
        self._resolving = False
        self._decided = False
        self._deadline: float | None = None
        # Earliest boot estimate seen while connected. An estimate read from a
        # value published a while ago is too late, never too early, so the
        # minimum is the closest to the truth.
        self._boot_min: float | None = None
        self._boot_before: float | None = None
        # When the node was last known to be running from that boot.
        self._running_at: float | None = None
        self._samples = 0
        self._reason_fresh = False
        self._wifi_signal: float | None = None

    # ----- what the recorder feeds in -------------------------------------

    def on_log(self, now: float, level: int, raw: bytes | str) -> None:
        """Keep a log message (possibly several lines, possibly coloured)."""
        text = raw.decode("utf-8", "backslashreplace") if isinstance(raw, bytes) else raw
        for part in _ANSI.sub("", text).splitlines():
            part = part.rstrip()
            if part:
                self._lines.append(Line(now, level, part))

    def on_disconnect(self, now: float, announced: bool) -> Outage | None:
        """The connection to the node ended."""
        self.connected = False
        if not self.ever_connected:
            return None
        closed = self._finalize(now) if self._resolving else None
        if self._open is None:
            self._open = Outage(
                start=now,
                announced=announced,
                lines=list(self._lines),
                wifi_signal=self._wifi_signal,
            )
            self._lines.clear()
        self._wifi_signal = None
        return closed

    def on_connect(
        self, now: float, compilation_time: str | None, esphome_version: str | None = None
    ) -> None:
        """The node answered again (or for the first time)."""
        self.connected = True
        self.ever_connected = True
        self._samples = 0
        self._reason_fresh = False
        outage = self._open
        if outage is not None and not self._resolving:
            outage.end = now
            outage.firmware_changed = bool(
                self.compilation_time
                and compilation_time
                and compilation_time != self.compilation_time
            )
            if outage.firmware_changed:
                # A new build cannot be running without a restart.
                outage.reboot = Reboot.CONFIRMED
            self._resolving = True
            self._decided = outage.firmware_changed
            self._deadline = now + self._grace
            self._boot_before = self._boot_min
        if compilation_time:
            self.compilation_time = compilation_time
        if esphome_version:
            self.esphome_version = esphome_version

    def on_sources(
        self, now: float, uptime: UptimeSource | None, has_reset_reason: bool
    ) -> Outage | None:
        """The node's optional sensors are known (after each connection)."""
        self.uptime = uptime
        self.has_reset_reason = has_reset_reason
        if not self._resolving:
            return None
        if self._decided:
            return self._close_or_wait_for_reason(now)
        if uptime is None or self._boot_before is None:
            # Nothing to compare: whether it restarted stays unknown.
            return self._finalize(now)
        return None

    def on_uptime(self, now: float, value: float | None, missing: bool) -> Outage | None:
        """A state of the uptime sensor arrived."""
        source = self.uptime
        if source is None:
            return None
        self._samples += 1
        boot = None if missing or value is None else source.boot_time(now, value)

        if not self._resolving:
            if boot is not None:
                self._boot_min = boot if self._boot_min is None else min(self._boot_min, boot)
                self._running_at = now
            return None
        if self._decided:
            return None
        outage = self._open
        before = self._boot_before
        if outage is None or before is None:
            return None

        if boot is None:
            if missing:
                # It had a value before the outage and has none now: the node
                # lost its state, so it restarted.
                return self._decide(now, Reboot.CONFIRMED)
            return None
        if boot - before <= source.margin:
            # An estimate can only be late. If even this one is not later
            # than the one before the outage, the node kept running.
            return self._decide(now, Reboot.EXCLUDED, boot)
        if self._running_at is not None and boot < self._running_at - source.margin:
            # It claims a boot from before we last saw it running, so the same
            # boot, read late. A real restart can only come after that moment.
            return self._decide(now, Reboot.EXCLUDED, boot)
        if source.is_timestamp or self._samples >= 2:
            # The timestamp flavour is exact. For the duration flavour the
            # first state after a connection may be a value published up to
            # one update interval ago; the second one is fresh.
            return self._decide(now, Reboot.CONFIRMED, boot)
        return None

    def on_wifi_signal(self, value: float | None, missing: bool) -> None:
        """A state of the Wi-Fi signal sensor arrived."""
        if missing or value is None or not math.isfinite(value):
            return
        self._wifi_signal = value

    def on_reset_reason(self, now: float, text: str | None) -> Outage | None:
        """A state of the reset-reason text sensor arrived."""
        if not text:
            return None
        self.reset_reason = text
        self._reason_fresh = True
        if self._resolving and self._decided:
            return self._finalize(now)
        return None

    def tick(self, now: float) -> Outage | None:
        """Close a resolving outage whose wait is over; drop old outages."""
        closed = None
        if self._resolving and self._deadline is not None and now >= self._deadline:
            closed = self._finalize(now)
        self._prune(now)
        return closed

    # ----- what the rest reads --------------------------------------------

    @property
    def deadline(self) -> float | None:
        """When `tick` must be called at the latest, None if nothing waits."""
        return self._deadline if self._resolving else None

    @property
    def away_since(self) -> float | None:
        """Start of the outage in progress, None if the node is reachable."""
        if self._open is not None and not self._resolving:
            return self._open.start
        return None

    @property
    def all_outages(self) -> list[Outage]:
        """Closed outages, plus the one in progress if there is one."""
        return self.outages if self._open is None else [*self.outages, self._open]

    @property
    def last_outage(self) -> Outage | None:
        return self.outages[-1] if self.outages else None

    @property
    def recent_lines(self) -> list[Line]:
        return list(self._lines)

    def count_since(self, now: float, seconds: float, *, suffered_only: bool = False) -> int:
        """Closed outages that started within the last `seconds`."""
        floor = now - seconds
        return sum(
            1
            for outage in self.outages
            if outage.start >= floor and (outage.suffered or not suffered_only)
        )

    def is_unstable(self, now: float, threshold: int, window_seconds: float) -> bool:
        return self.count_since(now, window_seconds, suffered_only=True) >= threshold

    # ----- persistence ----------------------------------------------------

    def as_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "compilation_time": self.compilation_time,
            "esphome_version": self.esphome_version,
            "outages": [outage.as_dict() for outage in self.outages],
        }

    def restore(self, raw: dict[str, Any]) -> None:
        """Load what a previous run saved. Tolerates a damaged entry."""
        self.compilation_time = raw.get("compilation_time") or None
        self.esphome_version = raw.get("esphome_version") or None
        outages: list[Outage] = []
        for item in raw.get("outages", []):
            try:
                outage = Outage.from_dict(item)
            except (KeyError, TypeError, ValueError):
                continue
            if outage.end is not None and outage.cause is not None:
                outages.append(outage)
        self.outages = outages

    # ----- internals ------------------------------------------------------

    def _decide(self, now: float, reboot: Reboot, boot: float | None = None) -> Outage | None:
        outage = self._open
        assert outage is not None
        outage.reboot = reboot
        self._decided = True
        if reboot is Reboot.CONFIRMED:
            self._boot_min = boot
        elif boot is not None and self._boot_min is not None:
            self._boot_min = min(self._boot_min, boot)
        return self._close_or_wait_for_reason(now)

    def _close_or_wait_for_reason(self, now: float) -> Outage | None:
        outage = self._open
        assert outage is not None
        if (
            outage.reboot is Reboot.CONFIRMED
            and self.has_reset_reason
            and not self._reason_fresh
        ):
            wait_until = now + REASON_WAIT_SECONDS
            if self._deadline is None or wait_until < self._deadline:
                self._deadline = wait_until
            return None
        return self._finalize(now)

    def _finalize(self, now: float) -> Outage | None:
        outage = self._open
        if outage is None:
            return None
        if outage.end is None:
            outage.end = now
        if not self._decided:
            # Never learnt whether it restarted: the old boot estimate can no
            # longer be trusted as a baseline.
            self._boot_min = None
        if outage.reboot is Reboot.CONFIRMED and self._reason_fresh:
            outage.reset_reason = self.reset_reason
        outage.cause = classify(outage.announced, outage.firmware_changed, outage.reboot)
        self.outages.append(outage)
        self._open = None
        self._resolving = False
        self._decided = False
        self._deadline = None
        self._boot_before = None
        self._prune(now)
        return outage

    def _prune(self, now: float) -> None:
        floor = now - self._retention
        if self.outages and (
            len(self.outages) > self._max_outages or self.outages[0].start < floor
        ):
            kept = [outage for outage in self.outages if outage.start >= floor]
            self.outages = kept[-self._max_outages :]
