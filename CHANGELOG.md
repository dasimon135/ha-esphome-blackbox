# Changelog

## Unreleased

First version.

- One recorder per ESPHome node set up in Home Assistant, as a second API
  client that only listens.
- Per node: outages in 24 hours, last outage, last cause, and an event entity
  carrying the lines logged before each outage.
- Restart confirmed or ruled out when the node has an `uptime` sensor; reset
  reason when it has the `debug` text sensor.
- A Repair when a node keeps dropping off, cleared automatically.
- Diagnostics download with every recorded outage, addresses masked.
