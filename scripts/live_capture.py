"""Run the recorders against real nodes, outside Home Assistant.

The nodes, their addresses and their encryption keys are read from a Home
Assistant `core.config_entries` file, exactly as the integration reads them
from the running instance. Nothing is sent to the nodes except the
subscriptions, and no key or address is printed.

Usage (from the repository root, in an environment with Home Assistant and
aioesphomeapi installed):

    python scripts/live_capture.py <path to .storage/core.config_entries> [seconds] [level]

It prints what each node allows (restart detection, reset reason), then each
outage as it is closed. Stop with Ctrl+C, or let the duration run out.
"""

from __future__ import annotations

import asyncio
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from custom_components.esphome_blackbox.journal import NodeJournal
from custom_components.esphome_blackbox.model import Outage
from custom_components.esphome_blackbox.recorder import NodeRecorder


def stamp() -> str:
    return time.strftime("%H:%M:%S")


def show_outage(name: str, outage: Outage) -> None:
    print(
        f"{stamp()} {name}: OUTAGE {outage.duration:.0f} s, cause={outage.cause}, "
        f"announced={outage.announced}, restart={outage.reboot}, "
        f"reason={outage.reset_reason}, firmware_changed={outage.firmware_changed}, "
        f"{len(outage.lines)} line(s) before",
        flush=True,
    )
    for line in outage.lines[-8:]:
        print(f"           | {time.strftime('%H:%M:%S', time.localtime(line.ts))} {line.text}")


async def main(path: str, seconds: float, level: str) -> None:
    entries = json.loads(Path(path).read_text(encoding="utf-8"))["data"]["entries"]
    recorders: dict[str, NodeRecorder] = {}
    seen: dict[str, tuple[bool, bool, bool, bool]] = {}

    for entry in entries:
        if entry["domain"] != "esphome" or entry.get("disabled_by"):
            continue
        data = entry["data"]
        name = entry["title"]
        journal = NodeJournal(name)
        recorders[name] = NodeRecorder(
            journal=journal,
            host=data["host"],
            port=data.get("port", 6053),
            password=data.get("password") or None,
            noise_psk=data.get("noise_psk") or None,
            log_level=level,
            on_outage=lambda outage, name=name: show_outage(name, outage),
        )

    print(f"{stamp()} {len(recorders)} node(s), log level {level}, {seconds:.0f} s", flush=True)
    for recorder in recorders.values():
        await recorder.start()

    end = time.monotonic() + seconds
    try:
        while time.monotonic() < end:
            await asyncio.sleep(1)
            for name, recorder in recorders.items():
                journal = recorder.journal
                state = (
                    journal.connected,
                    journal.uptime is not None,
                    journal.has_reset_reason,
                    recorder.deep_sleep,
                )
                if seen.get(name) == state:
                    continue
                seen[name] = state
                uptime = journal.uptime
                if uptime is None:
                    kind = "no"
                elif uptime.is_timestamp:
                    kind = "timestamp"
                else:
                    kind = f"duration x{uptime.unit_seconds:g}s"
                print(
                    f"{stamp()} {name}: connected={journal.connected} "
                    f"esphome={journal.esphome_version} uptime={kind} "
                    f"reset_reason={journal.has_reset_reason} sleeps={recorder.deep_sleep} "
                    f"error={type(recorder.last_error).__name__ if recorder.last_error else None}",
                    flush=True,
                )
    finally:
        print(f"{stamp()} --- summary", flush=True)
        for name, recorder in recorders.items():
            journal = recorder.journal
            print(
                f"  {name}: connected={journal.connected}, {len(journal.recent_lines)} line(s) "
                f"since the last outage, {len(journal.outages)} outage(s), "
                f"reset_reason={journal.reset_reason!r}, last_error={recorder.last_error!r}"
            )
            for line in journal.recent_lines[-3:]:
                print(f"           | {line.text[:150]}")
            await recorder.stop()


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    asyncio.run(
        main(
            sys.argv[1],
            float(sys.argv[2]) if len(sys.argv) > 2 else 60.0,
            sys.argv[3] if len(sys.argv) > 3 else "warn",
        )
    )
