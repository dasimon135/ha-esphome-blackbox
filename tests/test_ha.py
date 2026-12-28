"""The Home Assistant side, with the recorder replaced by a fake.

Needs Home Assistant's test harness, which does not load on Windows: these
tests are skipped there and run on Linux (CI, or the local docker image).
"""

from __future__ import annotations

import time
from types import SimpleNamespace
from typing import Any
from unittest.mock import patch

import pytest

# The bare package imports on Windows; it is the `.plugins` submodule, which
# provides the `hass` fixture, that needs the Unix-only fcntl.
pytest.importorskip("pytest_homeassistant_custom_component.plugins")

from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    MockModule,
    mock_integration,
)

from custom_components.esphome_blackbox.const import (
    CONF_EXCLUDED,
    CONF_LOG_LEVEL,
    CONF_THRESHOLD,
    CONF_WINDOW_MINUTES,
    DOMAIN,
)
from custom_components.esphome_blackbox.diagnostics import (
    async_get_config_entry_diagnostics,
)
from custom_components.esphome_blackbox.event import format_line
from custom_components.esphome_blackbox.frontend import CARD_URL, async_register_resource
from custom_components.esphome_blackbox.manager import format_age
from custom_components.esphome_blackbox.model import Cause, Line, Outage, Reboot
from homeassistant.config_entries import SOURCE_USER, ConfigEntryDisabler
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import issue_registry as ir

MAC = "aa:bb:cc:dd:ee:ff"
RECORDERS: list[FakeRecorder] = []


class FakeRecorder:
    """Stands in for NodeRecorder: remembers how it was built, connects nothing."""

    def __init__(self, **kwargs: Any) -> None:
        self.kwargs = kwargs
        self.journal = kwargs["journal"]
        self.host = kwargs["host"]
        self.log_level = kwargs["log_level"]
        self.deep_sleep = False
        self.last_error: str | None = None
        self.started = self.stopped = False
        RECORDERS.append(self)

    async def start(self) -> None:
        self.started = True

    async def stop(self) -> None:
        self.stopped = True

    def outage(self, start: float, cause: Cause = Cause.UNKNOWN) -> Outage:
        """Close an outage as the real recorder would."""
        outage = Outage(
            start=start,
            announced=False,
            lines=[Line(start - 1, 2, "[W][wifi:1]: lost 192.168.1.7 AA:BB:CC:DD:EE:FF")],
            end=start + 12,
            reboot=Reboot.UNKNOWN,
            cause=cause,
        )
        self.journal.outages.append(outage)
        self.kwargs["on_outage"](outage)
        self.kwargs["on_change"]()
        return outage


@pytest.fixture(autouse=True)
def _setup(enable_custom_integrations: None, mock_zeroconf: None, mock_async_zeroconf: None):
    RECORDERS.clear()
    with patch("custom_components.esphome_blackbox.manager.NodeRecorder", FakeRecorder):
        yield


def esphome_entry(
    hass: HomeAssistant, mac: str = MAC, title: str = "Node", **kwargs: Any
) -> MockConfigEntry:
    entry = MockConfigEntry(
        domain="esphome",
        title=title,
        unique_id=mac,
        data={"host": "192.168.1.7", "port": 6053, "password": "", "noise_psk": "secret"},
        **kwargs,
    )
    entry.add_to_hass(hass)
    # The device the ESPHome integration would have created.
    dr.async_get(hass).async_get_or_create(
        config_entry_id=entry.entry_id,
        connections={(dr.CONNECTION_NETWORK_MAC, mac)},
        name=title,
    )
    return entry


async def blackbox(hass: HomeAssistant, **options: Any) -> MockConfigEntry:
    entry = MockConfigEntry(domain=DOMAIN, title="ESPHome Blackbox", data={}, options=options)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


def entity_id(hass: HomeAssistant, platform: str, key: str, mac: str = MAC) -> str:
    found = er.async_get(hass).async_get_entity_id(platform, DOMAIN, f"{mac}_{key}")
    assert found is not None, f"no {platform} entity for {key}"
    return found


async def test_config_flow_has_nothing_to_enter_and_is_single(hass: HomeAssistant) -> None:
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    assert result["type"] is FlowResultType.FORM
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()

    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    assert result["type"] is FlowResultType.ABORT


async def test_one_recorder_per_node_built_from_its_entry(hass: HomeAssistant) -> None:
    esphome_entry(hass)
    esphome_entry(hass, "11:22:33:44:55:66", "Disabled", disabled_by=ConfigEntryDisabler.USER)
    await blackbox(hass)

    assert len(RECORDERS) == 1
    recorder = RECORDERS[0]
    assert recorder.started and recorder.host == "192.168.1.7"
    assert recorder.kwargs["noise_psk"] == "secret"
    assert recorder.kwargs["password"] is None
    assert recorder.log_level == "warn"


async def test_entities_sit_on_the_esphome_device(hass: HomeAssistant) -> None:
    node = esphome_entry(hass)
    await blackbox(hass)
    registry = er.async_get(hass)
    devices = dr.async_get(hass).async_get_devices(
        connections={(dr.CONNECTION_NETWORK_MAC, MAC)}
    )
    # Still one device, and still the ESPHome integration's alone.
    assert len(devices) == 1
    device = devices[0]
    assert device.config_entry_id == node.entry_id
    for platform, key in (
        ("sensor", "outages_24h"),
        ("sensor", "last_outage"),
        ("sensor", "last_cause"),
        ("event", "outage"),
    ):
        entity = registry.async_get(entity_id(hass, platform, key))
        assert entity is not None and entity.device_id == device.id
    assert len(dr.async_get(hass).devices) == 1
    assert hass.states.get(entity_id(hass, "sensor", "outages_24h")).state == "0"


async def test_an_outage_updates_sensors_and_fires_the_event(hass: HomeAssistant) -> None:
    esphome_entry(hass)
    await blackbox(hass)
    RECORDERS[0].outage(time.time() - 60, Cause.NETWORK)
    await hass.async_block_till_done()

    assert hass.states.get(entity_id(hass, "sensor", "outages_24h")).state == "1"
    assert hass.states.get(entity_id(hass, "sensor", "last_cause")).state == "network"
    last = hass.states.get(entity_id(hass, "sensor", "last_outage"))
    assert last.attributes["duration"] == 12.0
    event = hass.states.get(entity_id(hass, "event", "outage"))
    assert event.attributes["event_type"] == "network"
    assert event.attributes["lines"][0].endswith("AA:BB:CC:DD:EE:FF")


async def test_repair_is_raised_then_cleared(hass: HomeAssistant) -> None:
    esphome_entry(hass)
    entry = await blackbox(hass, **{CONF_THRESHOLD: 3, CONF_WINDOW_MINUTES: 10})
    issues = ir.async_get(hass)
    now = time.time()

    RECORDERS[0].outage(now - 120)
    RECORDERS[0].outage(now - 60)
    assert issues.async_get_issue(DOMAIN, f"unstable_{MAC}") is None
    # A firmware update is not something the node suffered.
    RECORDERS[0].outage(now - 30, Cause.FIRMWARE_UPDATE)
    assert issues.async_get_issue(DOMAIN, f"unstable_{MAC}") is None
    RECORDERS[0].outage(now - 10)
    issue = issues.async_get_issue(DOMAIN, f"unstable_{MAC}")
    assert issue is not None
    assert issue.translation_key == "unstable_no_uptime"
    assert issue.translation_placeholders["count"] == "3"

    # Later, the window has passed: the periodic check clears it.
    with patch("custom_components.esphome_blackbox.manager.time.time", return_value=now + 3600):
        entry.runtime_data._async_tick(None)
    assert issues.async_get_issue(DOMAIN, f"unstable_{MAC}") is None


async def test_nodes_are_followed_as_they_come_and_go(hass: HomeAssistant) -> None:
    await blackbox(hass)
    assert RECORDERS == []

    node = esphome_entry(hass, title="Draft")
    hass.config_entries.async_update_entry(node, title="Node")  # a change wakes the sync
    await hass.async_block_till_done()
    assert len(RECORDERS) == 1
    sensor = entity_id(hass, "sensor", "outages_24h")
    assert hass.states.get(sensor) is not None

    # A new address means a new recorder on the same journal.
    hass.config_entries.async_update_entry(node, data={**node.data, "host": "192.168.1.8"})
    await hass.async_block_till_done()
    assert len(RECORDERS) == 2 and RECORDERS[0].stopped
    assert RECORDERS[1].host == "192.168.1.8"
    assert RECORDERS[1].journal is RECORDERS[0].journal

    # Removing the entry makes Home Assistant load its integration; a stand-in
    # keeps the real ESPHome integration and its requirements out of the test.
    mock_integration(hass, MockModule("esphome"))
    await hass.config_entries.async_remove(node.entry_id)
    await hass.async_block_till_done()
    assert RECORDERS[1].stopped
    assert er.async_get(hass).async_get(sensor) is None


async def test_options_exclude_a_node_and_set_the_level(hass: HomeAssistant) -> None:
    node = esphome_entry(hass)
    entry = await blackbox(hass)
    assert len(RECORDERS) == 1

    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["type"] is FlowResultType.FORM
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {
            CONF_LOG_LEVEL: "info",
            CONF_EXCLUDED: [node.entry_id],
            CONF_THRESHOLD: 4,
            CONF_WINDOW_MINUTES: 30,
        },
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    # Reloaded: the first recorder stopped, and no new one for the excluded node.
    assert RECORDERS[0].stopped and len(RECORDERS) == 1


async def test_journals_survive_a_reload(hass: HomeAssistant) -> None:
    esphome_entry(hass)
    entry = await blackbox(hass)
    RECORDERS[0].outage(time.time() - 60, Cause.NETWORK)
    await hass.async_block_till_done()

    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert len(RECORDERS) == 2
    assert len(RECORDERS[1].journal.outages) == 1
    assert hass.states.get(entity_id(hass, "sensor", "outages_24h")).state == "1"


async def test_diagnostics_mask_addresses_and_carry_no_key(hass: HomeAssistant) -> None:
    esphome_entry(hass)
    entry = await blackbox(hass)
    RECORDERS[0].outage(time.time() - 60)
    await hass.async_block_till_done()

    whole = await async_get_config_entry_diagnostics(hass, entry)
    one = whole["nodes"][0]
    text = repr(whole)
    assert "secret" not in text and "192.168.1.7" not in text and "AA:BB:CC" not in text
    assert "lost **IP** **MAC**" in one["outages"][0]["lines"][0]


async def test_nodes_that_drop_together_name_each_other(hass: HomeAssistant) -> None:
    other_mac = "11:22:33:44:55:66"
    esphome_entry(hass, title="Kitchen")
    esphome_entry(hass, other_mac, "Garage")
    await blackbox(hass)
    kitchen, garage = RECORDERS
    now = time.time()
    kitchen.outage(now - 60)
    await hass.async_block_till_done()
    assert hass.states.get(entity_id(hass, "event", "outage")).attributes["together"] == []

    garage.outage(now - 50)
    await hass.async_block_till_done()
    event = hass.states.get(entity_id(hass, "event", "outage", other_mac))
    assert event.attributes["together"] == ["Kitchen"]
    assert event.attributes["nodes_followed"] == 2
    # The first node back learns about the second one afterwards.
    last = hass.states.get(entity_id(hass, "sensor", "last_outage"))
    assert last.attributes["together"] == ["Garage"]


async def test_an_old_line_shows_its_date_and_age(hass: HomeAssistant) -> None:
    line = Line(1_800_000_000.0, 2, "text")
    assert format_line(line, line.ts + 5).count("-") == 0
    assert format_line(line, line.ts + 2 * 86400).startswith("2027-01-1")
    assert [format_age(s) for s in (6, 600, 8040, 90000)] == ["6 s", "10 min", "2 h 14", "1 d 1 h"]


async def test_the_card_is_served_and_its_command_answers(
    hass: HomeAssistant, hass_ws_client: Any, hass_client: Any
) -> None:
    esphome_entry(hass)
    entry = await blackbox(hass)
    RECORDERS[0].outage(time.time() - 60, Cause.NETWORK)
    RECORDERS[0].outage(time.time() - 3 * 86400, Cause.NETWORK)

    client = await hass_ws_client(hass)
    await client.send_json_auto_id({"type": "esphome_blackbox/outages"})
    answer = await client.receive_json()
    assert answer["success"]
    (node,) = answer["result"]["nodes"]
    assert node["name"] == "Node" and len(node["outages"]) == 1
    assert node["outages"][0]["cause"] == "network"
    assert "secret" not in repr(answer) and "192.168.1.7" not in repr({**node, "outages": []})
    await client.send_json_auto_id({"type": "esphome_blackbox/outages", "hours": 168})
    assert len((await client.receive_json())["result"]["nodes"][0]["outages"]) == 2

    page = await (await hass_client()).get(CARD_URL)
    assert page.status == 200 and "esphome-blackbox-card" in await page.text()

    assert await hass.config_entries.async_unload(entry.entry_id)
    await client.send_json_auto_id({"type": "esphome_blackbox/outages"})
    assert (await client.receive_json())["error"]["code"] == "not_loaded"


async def test_the_resource_is_created_once_then_refreshed(hass: HomeAssistant) -> None:
    class Resources:
        loaded = True

        def __init__(self) -> None:
            self.items: list[dict[str, Any]] = [{"id": "x", "url": "/local/other.js"}]

        def async_items(self) -> list[dict[str, Any]]:
            return self.items

        async def async_create_item(self, data: dict[str, Any]) -> None:
            self.items.append({"id": "ours", **data})

        async def async_update_item(self, item_id: str, data: dict[str, Any]) -> None:
            next(item for item in self.items if item["id"] == item_id).update(data)

    resources = Resources()
    hass.data["lovelace"] = SimpleNamespace(resource_mode="yaml", resources=resources)
    await async_register_resource(hass, f"{CARD_URL}?v=1")
    assert len(resources.items) == 1  # a YAML resource list is the user's own

    hass.data["lovelace"].resource_mode = "storage"
    await async_register_resource(hass, f"{CARD_URL}?v=1")
    await async_register_resource(hass, f"{CARD_URL}?v=2")
    assert [item["url"] for item in resources.items] == ["/local/other.js", f"{CARD_URL}?v=2"]
