# Changelog

## [0.2.0] - 2026-12-28

### A dashboard card

One time line for all the nodes, a mark per outage, and what is known about the
one you tap. It ships with the integration: add a card and search for
"ESPHome Blackbox". Nodes without an outage take a single line.

### More context around each outage

- **Nodes that drop off together are reported together.** When several nodes
  go away within 90 seconds of each other, each outage names the others
  (`together`, next to `nodes_followed`). Five nodes out of eight at once
  points to the router or the access point, not to a node. Firmware updates
  and announced restarts are left out. The event of the first node back may
  fire before the others are noticed; its last outage sensor and the
  diagnostics are completed afterwards.
- **The age of the last line is shown.** At the default level a node can be
  silent for hours, and an old warning was easy to read as its last words.
  `last_line_age` gives the seconds between that line and the outage, the
  Repair shows it too, and a line from another day carries its date.
- **The Wi-Fi signal before the outage** (`wifi_signal`, in dBm), when the
  node already has a `wifi_signal` sensor with "WiFi" in its name.

### Fixed

- A connection loss could be reported as an unexpected restart when the
  node's uptime was read late, typically just after Home Assistant started. An
  uptime longer than the time since the node was last seen now always rules a
  restart out.

A node with a Wi-Fi signal sensor now also sends its states to this second
client, as nodes with an uptime or reset-reason sensor already did. Nothing to
change in the firmware or the options, and recorded outages are kept. An outage
recorded before this version keeps the cause it was given.

### What has been seen on hardware

The card, the age of the last line and the Wi-Fi signal have run on a Home
Assistant with eight ESPHome nodes. Nodes dropping off together has not
happened there yet: that part is covered by the tests only.

## [0.1.1] - 2026-12-27

### Real node restarts have now been observed

Documentation only: the integration behaves exactly as in 0.1.0, and there is
nothing to gain from updating beyond the version number.

The 0.1.0 notes said that a real node restart had never been seen on hardware.
Two have been since, on ESP32 nodes with the `uptime` and `debug` sensors, and
both were read correctly:

- a firmware update over Wi-Fi: restart confirmed, reset reason attached, and
  the update's own log lines kept;
- an unexpected restart after 14 minutes away: restart confirmed, with the
  reset reason "Reboot request from wifi".

The README's Status section now lists what has been seen on hardware. Still
covered by the tests only: a restart the node announces without a firmware
change (restart button, safe reboot), and nodes that use deep sleep.

## [0.1.0] - 2026-12-27

### First release: a record of every time an ESPHome node drops off

When an ESPHome node goes unavailable, Home Assistant shows that it happened
and nothing else: not how often, not for how long, and not what the node was
logging just before. The lines that would explain it are gone by the time
anyone opens the log viewer. This integration keeps them.

- One recorder per ESPHome node already set up in Home Assistant. It connects
  as a second API client that only listens: it sends no command, restarts
  nothing, and needs no change to the node's YAML.
- Per node: outages in the last 24 hours, the last outage, its cause, and an
  event entity carrying the lines logged before each outage.
- When the node has an `uptime` sensor, each outage is settled as a restart
  or as a plain connection loss. When it has the `debug` reset-reason text
  sensor, the reason is attached. Without either, the outage is still counted
  and timed, with the cause reported as unknown rather than guessed.
- A Repair when a node keeps dropping off (5 outages in 60 minutes by
  default), cleared by itself once the node is stable.
- Diagnostics download with every recorded outage, addresses masked.
- A restart of Home Assistant itself is not counted as an outage.

What it costs: one API connection per node, out of the 4 (ESP8266) or 5
(ESP32) a node accepts by default. Nodes that sleep by design are left alone.

How far it has been validated: it runs on one Home Assistant 2026.12.3 with
eight nodes on ESPHome 2026.12.2, encrypted and not, where two Home Assistant
restarts were correctly ignored. A connection cut on purpose, from the test
script in `scripts/` against the same nodes, was classified correctly with
and without `uptime`. A real node restart has not been observed on hardware
yet: that path, and the reset reason, are covered by the tests only. Requires
Home Assistant 2026.10 or newer.
