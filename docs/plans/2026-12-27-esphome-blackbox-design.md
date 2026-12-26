# ESPHome Blackbox: design

Date: 2026-12-27. Status: validated section by section, then built.

## Purpose

When an ESPHome node drops off, say when, how often, and what it was saying
just before. Home Assistant core can forward a node's logs into its own log
(`subscribe_logs`), but keeps nothing per node, does not count outages and
cannot tell a restart from a network drop.

## Decisions

| Question | Decision |
|---|---|
| Inside BlueSight or separate | Separate integration. BlueSight is about Bluetooth proxies; this covers every ESPHome node. BlueSight may read it later. |
| Main problem | "Why did this node drop off or restart?", not a log viewer and not a health board. |
| Firmware changes | None required. Optional extras are read when the node has them: `uptime` (restart confirmed or excluded) and `debug` (reset reason). |
| How lines are received | A second native API client per node, next to Home Assistant's own. Host, port and encryption key come from the existing ESPHome config entries. |
| Where the result shows | Entities, a Repair, and diagnostics. No card in the first version. |

## What can and cannot be known

The native API exposes neither uptime nor a boot counter. On reconnection a
node that crashed and a node that lost Wi-Fi look the same. So:

| The node has | What is asserted |
|---|---|
| Nothing special | An outage happened, when, for how long, announced by the node or not, its last lines before, and whether the firmware changed meanwhile |
| An `uptime` sensor | Also: restart confirmed, or excluded |
| A `debug` reset-reason text sensor | Also: the reset reason |

The entities therefore speak of "outages". "Restart" is only stated when it is
known.

Nothing is seen while Home Assistant itself is down. A node that restarted
meanwhile is not recorded as an outage.

## Architecture

- `model.py`, `journal.py`, `probe.py`: pure Python. The outage record, the
  per-node journal (ring of recent lines, open outage, restart resolution,
  counting, pruning) and the detection of the optional sensors.
- `recorder.py`: one `NodeRecorder` per node, built on `aioesphomeapi`
  (`APIClient` + `ReconnectLogic`). No Home Assistant import, so it also runs
  from a plain script against real nodes.
- `manager.py`: the Home Assistant side. Follows the ESPHome config entries,
  starts and stops recorders, persists journals, raises and clears Repairs.
- `sensor.py`, `event.py`, `diagnostics.py`, `config_flow.py`.

The recorder subscribes to logs at WARN by default. It subscribes to states
only when the node has an uptime or reset-reason sensor, so a node without
them gets no extra state traffic.

## Restart resolution

The estimated boot time is `now - uptime` (or the value itself for the
timestamp flavour of the sensor). The last estimate before the outage is
compared with the first one after it: later by more than a margin means the
node restarted. Comparing boot estimates, not the disconnect time, matters
because a crash is only noticed when the connection times out, by which time
the node may already be back up.

An uptime sensor that had a value before the outage and reports "no state yet"
after it also means a restart.

## Cause

| Condition | Cause |
|---|---|
| Compilation time changed | `firmware_update` |
| Restart confirmed, announced | `restart` |
| Restart confirmed, not announced | `unexpected_restart` |
| Restart excluded | `network` |
| Unknown, announced | `restart` (a node says goodbye when it shuts down) |
| Unknown, not announced | `unknown` |

`unexpected_restart`, `network` and `unknown` count towards the Repair.

## Storage

One Home Assistant `Store` file. Per node: up to 100 outages, 30 days, 50
lines each. Only lines attached to an outage are written, never the full log
stream.

The line count was 200 in the first sketch. It is 50 because the store is one
JSON file rewritten on each save.

## Entities (per node, on the existing ESPHome device)

- `sensor` outages in the last 24 hours
- `sensor` last outage (timestamp)
- `sensor` last cause (enum)
- `event` outage, with the last lines as an attribute kept out of the recorder

## Repair

Raised when a node has 5 or more suffered outages within 60 minutes, cleared
when it no longer does. Both numbers are options.

## Out of scope for the first version

A card, a live log viewer, a firmware component, BlueSight correlation.
