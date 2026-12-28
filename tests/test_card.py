"""The card, rendered under Node by card_harness.js."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest

NODE = shutil.which("node")
HERE = Path(__file__).parent
CARD = HERE.parent / "custom_components/esphome_blackbox/frontend/www/esphome-blackbox-card.js"
NOW = 1_800_000_000.0

pytestmark = pytest.mark.skipif(NODE is None, reason="node is not installed")


def outage(ago: float, cause: str | None = "network", length: float | None = 5, **more: Any) -> dict:
    start = NOW - ago
    base = {
        "start": start,
        "end": None if length is None else start + length,
        "cause": cause,
        "reset_reason": None,
        "wifi_signal": None,
        "together": [],
        "lines": [],
    }
    return {**base, **more}


def node(name: str, *outages: dict, uptime: bool = True) -> dict:
    return {
        "id": name.lower(),
        "name": name,
        "reachable": True,
        "restart_detection": uptime,
        "outages": list(outages),
    }


def answer(*nodes: dict, hours: int = 24) -> dict:
    return {"now": NOW, "hours": hours, "nodes": list(nodes)}


def render(*answers: dict | None, **scenario: Any) -> dict:
    done = subprocess.run(
        [str(NODE), str(HERE / "card_harness.js"), json.dumps({"answers": answers, **scenario})],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
        timeout=30,
    )
    return json.loads(done.stdout)


def test_latest_outage_is_open_and_calm_nodes_take_one_line() -> None:
    out = render(
        answer(
            node("Fan", outage(7200, "unexpected_restart", 840, reset_reason="Reboot request from wifi", wifi_signal=-84.0)),
            node("Porch"),
            node("Attic"),
        )
    )
    assert "1 outage over 24 hours" in out["text"]
    assert "Fan · Unexpected restart" in out["text"] and "for 14 min" in out["text"]
    assert "Reboot request from wifi" in out["text"] and "-84 dBm" in out["text"]
    assert "2 nodes without an outage: Porch, Attic" in out["text"]
    assert [mark["on"] for mark in out["marks"]] == ["true"]
    assert out["disabled"] == ["prev", "next"]
    assert out["calls"] == [{"type": "esphome_blackbox/outages", "hours": 24}]


def test_a_group_points_to_the_network() -> None:
    names = ["A", "B", "C"]
    nodes = [node(n, outage(3600, "unknown", together=[o for o in names if o != n]), uptime=False) for n in names]
    out = render(answer(*nodes, node("D")))
    assert "3 nodes out of 4 dropped off together" in out["text"]
    assert "router or the access point" in out["text"]
    assert out["bands"] == 3  # one group, drawn on each of its three rows

    pair = [node(n, outage(3600, together=[o for o in "AB" if o != n])) for n in "AB"]
    out = render(answer(*pair))
    assert "router" not in out["text"] and out["bands"] == 0
    assert "Dropped off at the same time" in out["text"]


def test_lines_carry_their_age_and_the_rest_is_one_click_away() -> None:
    start = NOW - 60
    lines = [[start - age, 2, f"line {age}"] for age in (8040, 600, 48, 31, 6)]
    data = answer(node("Fan", outage(60, lines=lines)))
    out = render(data)
    assert out["lines"] == ["10 min before line 600", "48 s before line 48", "31 s before line 31", "6 s before line 6"]
    assert "Show all 5 lines" in out["text"]
    out = render(data, steps=[{"click": "more"}])
    assert out["lines"][0] == "2 h 14 before line 8040" and len(out["lines"]) == 5


def test_an_outage_in_progress_reaches_now_and_claims_no_cause() -> None:
    out = render(answer(node("Fan", outage(6 * 3600, None, None))))
    mark = out["marks"][0]
    assert mark["kind"] == "ongoing" and mark["left"] == "75%" and mark["width"].startswith("calc(25%")
    assert "Not back yet" in out["text"] and "for 6 h 00 so far" in out["text"]


def test_moving_between_outages_keeps_the_focus() -> None:
    data = answer(node("Fan", outage(7200), outage(3600)))
    out = render(data, steps=[{"click": "prev"}])
    assert [mark["on"] for mark in out["marks"]] == ["true", "false"]
    assert out["focused"] == "prev" and out["disabled"] == ["prev"]
    out = render(data, steps=[{"click": out["marks"][0]["key"]}])
    assert out["focused"] == out["marks"][0]["key"]


def test_it_reads_again_only_when_a_blackbox_entity_changed() -> None:
    entities = {
        "sensor.a": {"entity_id": "sensor.a", "platform": "esphome_blackbox"},
        "sensor.b": {"entity_id": "sensor.b", "platform": "other"},
    }
    before = {"sensor.a": {"last_updated": "1"}, "sensor.b": {"last_updated": "1"}}
    other = {**before, "sensor.b": {"last_updated": "2"}}
    ours = {**before, "sensor.a": {"last_updated": "2"}}
    data = answer(node("Fan"))
    hass = {"entities": entities, "states": before}
    assert len(render(data, hass=hass, steps=[{"hass": {"states": other}}])["calls"]) == 1
    assert len(render(data, hass=hass, steps=[{"hass": {"states": ours}}])["calls"]) == 2


def test_no_outage_and_no_answer_both_say_so() -> None:
    assert "No outage in this period" in render(answer(node("Fan")))["text"]
    assert "does not answer" in render(None)["text"]


def test_french_and_both_languages_have_the_same_strings() -> None:
    out = render(answer(node("Volets", outage(60)), hours=72), hass={"language": "fr"}, config={"hours": 72})
    assert "1 coupure sur 3 jours" in out["text"] and "Connexion perdue" in out["text"]
    source = CARD.read_text(encoding="utf-8")
    en, fr = source.split("  en: {", 1)[1].split("  fr: {", 1)
    keys = [re.findall(r"^    (\w+):", part.split("\n  },", 1)[0], re.M) for part in (en, fr)]
    assert keys[0] == keys[1] and len(keys[0]) > 30
