# ESPHome Blackbox

When an ESPHome node drops off, this tells you when, how often, and what it
was saying just before.

Home Assistant shows that a node is `unavailable`. It does not keep what the
node logged in the seconds before, does not count how often it happens, and
does not tell a node that restarted from one that only lost its Wi-Fi. ESPHome
Blackbox does those three things, for every ESPHome node you already have.

> **What it does on its own:** it listens. It opens a second connection to
> each node, next to Home Assistant's own, and subscribes to its logs. It
> never sends a command, never restarts a node, and needs no change to your
> firmware.

## Will this be useful to me?

**If a node of yours drops off now and then and you do not know why**, yes.
You get the last lines it logged before each outage, and a count per day.

**If one keeps restarting**, a Repair tells you so, with the last line it sent.

**If your nodes never misbehave**, the sensors will read zero. That is fine,
and not urgent.

## What it can and cannot know

ESPHome's API does not tell a client whether a node has restarted. So what
this integration can state depends on what the node exposes:

| The node has | What you get |
|---|---|
| Nothing special | Each outage: when, how long, announced by the node or not, the lines before it, and whether the firmware changed meanwhile |
| An `uptime` sensor | Also: restart confirmed, or ruled out (a plain connection loss) |
| A `debug` reset-reason text sensor | Also: the reason of the restart (power-on, watchdog, crash, software) |
| A `wifi_signal` sensor with "WiFi" in its name | Also: the last signal reported before the outage |

All are standard ESPHome components. To add them:

```yaml
debug:

sensor:
  - platform: uptime
    name: Uptime
  - platform: wifi_signal
    name: WiFi Signal

text_sensor:
  - platform: debug
    reset_reason:
      name: Reset reason
```

Two limits to know about:

- **Nothing is recorded while Home Assistant itself is down.** A node that
  restarted during a Home Assistant restart is not an outage here.
- **Nodes that use deep sleep are left alone.** Dropping off is their normal
  life.

## Installation

From the Marketplace (HACS before Home Assistant 2026.11), as a custom repository
of type *Integration*, then
**Settings > Devices & services > Add integration > ESPHome Blackbox**. There
is nothing to enter: every ESPHome node set up in Home Assistant is followed,
using the address and encryption key Home Assistant already has.

Requires Home Assistant 2026.10 or newer.

## What you get

For each node, on its existing ESPHome device page:

| Entity | What it shows |
|---|---|
| **Outages in 24 hours** | How many times the node dropped off in the last 24 hours |
| **Last outage** | When, with duration and restart status as attributes |
| **Last outage cause** | Firmware update, restart, unexpected restart, connection lost, or unknown |
| **Outage** (event) | Fires once per outage, when the node is back. Carries the last lines logged before it, for notifications and automations |

All four are diagnostic entities.

The event and the last outage also carry:

| Attribute | What it says |
|---|---|
| `together` | The other nodes that dropped off within 90 seconds. Several at once points to the router or the access point |
| `nodes_followed` | How many nodes are followed in all |
| `last_line_age` | Seconds between the last line and the outage. A large number means that line probably does not explain it |
| `wifi_signal` | Last Wi-Fi signal before the outage, in dBm, if the node reports it |

### Causes

| Cause | Meaning |
|---|---|
| Firmware update | The node came back with a different build |
| Restart | The node restarted and said goodbye first (restart button, safe reboot) |
| Unexpected restart | The node restarted without warning (needs `uptime`) |
| Connection lost | The node kept running; only the connection dropped (needs `uptime`) |
| Unknown | The node went away without warning, and it has no `uptime` sensor to tell which |

### The card

A dashboard card comes with the integration. Edit a dashboard, add a card and
search for **ESPHome Blackbox**. (Dashboards managed in YAML need the resource
`/esphome_blackbox/esphome-blackbox-card.js`, type `module`.)

It draws one line per node that dropped off, with a mark per outage, colored by
cause. Outages of three nodes or more at once stand out as a column. Tap a mark
to see what is known about it: the cause in plain words, the reset reason, the
Wi-Fi signal, the other nodes involved, and the last lines with their age.

```yaml
type: custom:esphome-blackbox-card
hours: 24  # optional, 1 to 720
title: ESPHome outages  # optional
```

In English and French, following your Home Assistant profile.

### Repair

A Repair is raised when a node has 5 outages it did not choose within 60
minutes, and goes away by itself when it is stable again. Restarts you asked
for and firmware updates are not counted. Both numbers are options.

### Diagnostics

**Settings > Devices & services > ESPHome Blackbox > Download diagnostics**
gives every recorded outage of every node, with all the lines kept. IP and
MAC addresses are masked, and no encryption key is ever written.

## Options

| Option | Default | |
|---|---|---|
| Lines to keep | Warnings and errors | A node only sends what its own `logger:` level allows. On a Bluetooth proxy, "Info" is mostly Bluetooth stack chatter and pushes the useful lines out |
| Nodes to leave alone | none | No connection is opened to these |
| Outages before a Repair | 5 | |
| Within | 60 min | |

## Cost on the node

One more API connection per node. An ESP8266 accepts 4 by default and an
ESP32 5; Home Assistant uses one. The node also sends its log lines twice,
once to each client, at the level chosen above. When the node has an uptime,
reset-reason or Wi-Fi signal sensor, its states are sent to this second client too; otherwise
they are not.

The last 50 lines per node are kept in memory. Only the lines attached to an
outage are written to disk, for up to 100 outages and 30 days per node.

## Example: a notification with the last lines

```yaml
triggers:
  - trigger: state
    entity_id: event.kitchen_node_outage
actions:
  - action: notify.mobile_app_phone
    data:
      title: "Kitchen node dropped off ({{ trigger.to_state.attributes.event_type }})"
      message: "{{ trigger.to_state.attributes.lines[-5:] | join('\n') }}"
```

## Trying it against your nodes without installing

`scripts/live_capture.py` runs the same recorders from a terminal, reading the
nodes from a copy of Home Assistant's `core.config_entries` file. See its
header.

## Status

Young, and running on one Home Assistant with eight ESPHome nodes. Seen on that
hardware so far:

- connecting with and without API encryption;
- connection losses: "connection lost" on a node with `uptime`, "unknown" on a
  node without;
- a firmware update over Wi-Fi: restart confirmed, with its reset reason and
  the update's own log lines attached;
- an unexpected restart, after 14 minutes away: restart confirmed, with the
  reset reason "Reboot request from wifi";
- the Repair, raised on a node that dropped off five times within an hour;
- the card, the age of the last line, and the Wi-Fi signal before an outage.

Covered by the tests only: several nodes dropping off together, a restart the
node announces without a firmware change (restart button, safe reboot), and
nodes that use deep sleep.
