"""The per-node journal: outages, restart resolution, counting, pruning."""

from __future__ import annotations

from custom_components.esphome_blackbox.journal import REASON_WAIT_SECONDS, NodeJournal
from custom_components.esphome_blackbox.model import Cause, Outage, Reboot, classify, group_together
from custom_components.esphome_blackbox.probe import UptimeSource

T0 = 1_800_000_000.0
SECONDS = UptimeSource(key=1, is_timestamp=False)
STAMP = UptimeSource(key=1, is_timestamp=True)


def connected(uptime: UptimeSource | None = None, reason: bool = False) -> NodeJournal:
    """A journal whose node is connected, with one fresh uptime sample."""
    journal = NodeJournal("node")
    journal.on_connect(T0, "Dec 1 2026, 10:00:00", "2026.12.0")
    assert journal.on_sources(T0, uptime, reason) is None
    if uptime is not None:
        # Booted 1000 s before T0.
        value = T0 - 1000 if uptime.is_timestamp else 1000.0
        journal.on_uptime(T0, value, False)
    return journal


def test_classify_table() -> None:
    assert classify(False, True, Reboot.CONFIRMED) is Cause.FIRMWARE_UPDATE
    assert classify(True, False, Reboot.CONFIRMED) is Cause.RESTART
    assert classify(False, False, Reboot.CONFIRMED) is Cause.UNEXPECTED_RESTART
    assert classify(False, False, Reboot.EXCLUDED) is Cause.NETWORK
    assert classify(True, False, Reboot.UNKNOWN) is Cause.RESTART
    assert classify(False, False, Reboot.UNKNOWN) is Cause.UNKNOWN


def test_first_connection_is_not_an_outage() -> None:
    journal = NodeJournal("node")
    # Connection attempts failing before the first success record nothing.
    assert journal.on_disconnect(T0, False) is None
    journal.on_connect(T0 + 5, "build", "2026.12.0")
    assert journal.on_sources(T0 + 5, None, False) is None
    assert journal.outages == []
    assert journal.away_since is None


def test_outage_without_uptime_closes_at_once_as_unknown() -> None:
    journal = connected()
    journal.on_log(T0 + 1, 2, b"\x1b[0;33m[W][wifi:123]: weak signal\x1b[0m")
    journal.on_log(T0 + 2, 1, "[E][api:1]: boom\n[E][api:2]: again")

    assert journal.on_disconnect(T0 + 10, False) is None
    assert journal.away_since == T0 + 10
    journal.on_connect(T0 + 40, "Dec 1 2026, 10:00:00", "2026.12.0")
    outage = journal.on_sources(T0 + 40, None, False)

    assert outage is not None
    assert outage.duration == 30
    assert outage.cause is Cause.UNKNOWN
    assert outage.reboot is Reboot.UNKNOWN
    # ANSI colours are stripped and a multi-line message is split.
    assert [line.text for line in outage.lines] == [
        "[W][wifi:123]: weak signal",
        "[E][api:1]: boom",
        "[E][api:2]: again",
    ]
    assert journal.away_since is None
    assert journal.last_outage is outage
    # The frozen lines are not repeated in the next outage.
    assert journal.recent_lines == []


def test_announced_outage_without_uptime_is_a_restart() -> None:
    journal = connected()
    journal.on_disconnect(T0 + 10, True)
    journal.on_connect(T0 + 20, "Dec 1 2026, 10:00:00")
    outage = journal.on_sources(T0 + 20, None, False)
    assert outage is not None and outage.cause is Cause.RESTART
    assert not outage.suffered


def test_changed_build_is_a_firmware_update() -> None:
    journal = connected()
    journal.on_disconnect(T0 + 10, True)
    journal.on_connect(T0 + 60, "Dec 27 2026, 01:00:00", "2026.12.1")
    outage = journal.on_sources(T0 + 60, None, False)
    assert outage is not None
    assert outage.cause is Cause.FIRMWARE_UPDATE
    assert outage.firmware_changed and outage.reboot is Reboot.CONFIRMED
    assert journal.compilation_time == "Dec 27 2026, 01:00:00"


def test_uptime_that_kept_counting_excludes_a_restart() -> None:
    journal = connected(SECONDS)
    journal.on_disconnect(T0 + 100, False)
    journal.on_connect(T0 + 160, "Dec 1 2026, 10:00:00")
    assert journal.on_sources(T0 + 160, SECONDS, False) is None
    # Published 30 s ago, so the estimate is late by more than the margin. It
    # still points to a boot from before the node was last seen running.
    outage = journal.on_uptime(T0 + 160, 1130.0, False)
    assert outage is not None
    assert outage.reboot is Reboot.EXCLUDED
    assert outage.cause is Cause.NETWORK


def test_first_state_already_proving_no_restart_closes_at_once() -> None:
    journal = connected(SECONDS)
    journal.on_disconnect(T0 + 100, False)
    journal.on_connect(T0 + 160, "Dec 1 2026, 10:00:00")
    journal.on_sources(T0 + 160, SECONDS, False)
    outage = journal.on_uptime(T0 + 160, 1158.0, False)
    assert outage is not None and outage.cause is Cause.NETWORK


def test_small_uptime_after_outage_confirms_a_restart() -> None:
    journal = connected(SECONDS)
    # A crash is noticed late: the node is already back up at disconnect time.
    journal.on_disconnect(T0 + 100, False)
    journal.on_connect(T0 + 105, "Dec 1 2026, 10:00:00")
    journal.on_sources(T0 + 105, SECONDS, False)
    assert journal.on_uptime(T0 + 105, 60.0, False) is None  # may be stale
    outage = journal.on_uptime(T0 + 165, 120.0, False)
    assert outage is not None
    assert outage.reboot is Reboot.CONFIRMED
    assert outage.cause is Cause.UNEXPECTED_RESTART


def test_uptime_without_state_after_outage_confirms_a_restart() -> None:
    journal = connected(SECONDS)
    journal.on_disconnect(T0 + 100, False)
    journal.on_connect(T0 + 110, "Dec 1 2026, 10:00:00")
    journal.on_sources(T0 + 110, SECONDS, False)
    outage = journal.on_uptime(T0 + 110, None, True)
    assert outage is not None and outage.cause is Cause.UNEXPECTED_RESTART


def test_timestamp_uptime_is_decided_on_the_first_state() -> None:
    journal = connected(STAMP)
    journal.on_disconnect(T0 + 100, True)
    journal.on_connect(T0 + 130, "Dec 1 2026, 10:00:00")
    journal.on_sources(T0 + 130, STAMP, False)
    outage = journal.on_uptime(T0 + 130, T0 + 110, False)
    assert outage is not None and outage.cause is Cause.RESTART

    journal.on_disconnect(T0 + 500, False)
    journal.on_connect(T0 + 530, "Dec 1 2026, 10:00:00")
    journal.on_sources(T0 + 530, STAMP, False)
    outage = journal.on_uptime(T0 + 530, T0 + 110, False)
    assert outage is not None and outage.cause is Cause.NETWORK


def test_reset_reason_is_attached_to_a_confirmed_restart_only() -> None:
    journal = connected(SECONDS, reason=True)
    journal.on_reset_reason(T0, "power-on event")

    journal.on_disconnect(T0 + 100, False)
    journal.on_connect(T0 + 110, "Dec 1 2026, 10:00:00")
    journal.on_sources(T0 + 110, SECONDS, True)
    # Restart confirmed, but the reason has not arrived yet: wait for it.
    assert journal.on_uptime(T0 + 110, None, True) is None
    assert journal.deadline == T0 + 110 + REASON_WAIT_SECONDS
    outage = journal.on_reset_reason(T0 + 111, "task watchdog")
    assert outage is not None
    assert outage.reset_reason == "task watchdog"

    # A network drop keeps the old reason on the sensor: it must not be
    # reported as the reason of this outage.
    journal.on_uptime(T0 + 170, 60.0, False)
    journal.on_disconnect(T0 + 200, False)
    journal.on_connect(T0 + 230, "Dec 1 2026, 10:00:00")
    journal.on_sources(T0 + 230, SECONDS, True)
    journal.on_reset_reason(T0 + 230, "task watchdog")
    outage = journal.on_uptime(T0 + 230, 120.0, False)
    assert outage is not None
    assert outage.cause is Cause.NETWORK and outage.reset_reason is None


def test_reason_that_never_comes_does_not_hold_the_outage_forever() -> None:
    journal = connected(SECONDS, reason=True)
    journal.on_disconnect(T0 + 100, False)
    journal.on_connect(T0 + 110, "Dec 1 2026, 10:00:00")
    journal.on_sources(T0 + 110, SECONDS, True)
    journal.on_uptime(T0 + 110, None, True)
    assert journal.tick(T0 + 112) is None
    outage = journal.tick(T0 + 110 + REASON_WAIT_SECONDS)
    assert outage is not None
    assert outage.cause is Cause.UNEXPECTED_RESTART and outage.reset_reason is None


def test_silent_uptime_ends_as_unknown_at_the_deadline() -> None:
    journal = connected(SECONDS)
    journal.on_disconnect(T0 + 100, False)
    journal.on_connect(T0 + 110, "Dec 1 2026, 10:00:00")
    assert journal.on_sources(T0 + 110, SECONDS, False) is None
    deadline = journal.deadline
    assert deadline is not None
    assert journal.tick(deadline - 1) is None
    outage = journal.tick(deadline)
    assert outage is not None and outage.cause is Cause.UNKNOWN
    assert journal.deadline is None


def test_dropping_again_while_resolving_closes_the_first_outage() -> None:
    journal = connected(SECONDS)
    journal.on_disconnect(T0 + 100, False)
    journal.on_connect(T0 + 110, "Dec 1 2026, 10:00:00")
    journal.on_sources(T0 + 110, SECONDS, False)
    first = journal.on_disconnect(T0 + 115, False)
    assert first is not None and first.cause is Cause.UNKNOWN
    assert journal.away_since == T0 + 115
    journal.on_connect(T0 + 130, "Dec 1 2026, 10:00:00")
    # The baseline was lost with the unresolved outage: unknown again.
    second = journal.on_sources(T0 + 130, SECONDS, False)
    assert second is not None and second.cause is Cause.UNKNOWN
    assert len(journal.outages) == 2


def test_counting_and_instability() -> None:
    journal = connected()
    for i in range(5):
        start = T0 + 100 + i * 60
        journal.on_disconnect(start, i == 0)  # the first one is announced
        journal.on_connect(start + 5, "Dec 1 2026, 10:00:00")
        journal.on_sources(start + 5, None, False)
    now = T0 + 500
    assert journal.count_since(now, 86400) == 5
    assert journal.count_since(now, 86400, suffered_only=True) == 4
    assert journal.is_unstable(now, 4, 3600)
    assert not journal.is_unstable(now, 5, 3600)
    assert not journal.is_unstable(now + 7200, 4, 3600)


def test_pruning_by_age_and_by_count() -> None:
    journal = NodeJournal("node", max_outages=3, retention_seconds=1000.0)
    journal.on_connect(T0, "build")
    journal.on_sources(T0, None, False)
    for i in range(5):
        start = T0 + 10 + i * 10
        journal.on_disconnect(start, False)
        journal.on_connect(start + 1, "build")
        journal.on_sources(start + 1, None, False)
    assert [o.start for o in journal.outages] == [T0 + 30, T0 + 40, T0 + 50]
    journal.tick(T0 + 1045)
    assert [o.start for o in journal.outages] == [T0 + 50]


def test_save_and_restore_round_trip() -> None:
    journal = connected()
    journal.on_log(T0 + 1, 2, "[W][x:1]: careful")
    journal.on_disconnect(T0 + 10, False)
    journal.on_connect(T0 + 20, "Dec 1 2026, 10:00:00")
    journal.on_sources(T0 + 20, None, False)

    saved = journal.as_dict()
    saved["outages"].append({"broken": True})  # a damaged entry is skipped
    restored = NodeJournal("node")
    restored.restore(saved)

    assert restored.compilation_time == "Dec 1 2026, 10:00:00"
    assert len(restored.outages) == 1
    outage = restored.outages[0]
    assert outage.cause is Cause.UNKNOWN and outage.duration == 10
    assert outage.lines[0].text == "[W][x:1]: careful"
    # A restored journal has not connected yet in this run.
    assert not restored.ever_connected


def test_wifi_signal_is_frozen_then_forgotten() -> None:
    journal = connected()
    journal.on_wifi_signal(-61.0, False)
    journal.on_wifi_signal(-84.0, False)
    journal.on_wifi_signal(None, True)
    journal.on_wifi_signal(float("nan"), False)
    journal.on_disconnect(T0 + 10, False)
    journal.on_connect(T0 + 20, None)
    first = journal.on_sources(T0 + 20, None, False)
    assert first is not None and first.wifi_signal == -84.0

    # No new reading since: the old one must not be attached to this outage.
    journal.on_disconnect(T0 + 30, False)
    journal.on_connect(T0 + 40, None)
    second = journal.on_sources(T0 + 40, None, False)
    assert second is not None and second.wifi_signal is None


def test_age_of_the_last_line() -> None:
    journal = connected()
    journal.on_log(T0 + 1, 2, "old line")
    journal.on_disconnect(T0 + 7201, False)
    assert journal.all_outages[-1].last_line_age == 7200
    assert Outage(start=T0, announced=False).last_line_age is None


def test_outages_at_the_same_time_are_linked_both_ways() -> None:
    mine = Outage(start=T0, announced=False)
    close = Outage(start=T0 + 80, announced=False)
    later = Outage(start=T0 + 200, announced=False)
    updated = Outage(start=T0 + 5, announced=False, firmware_changed=True)
    others = [("B", [close]), ("C", [later]), ("D", [updated])]
    assert group_together("A", mine, others, 90)
    assert mine.together == ["B"] and close.together == ["A"]
    assert later.together == [] and updated.together == []
    # Seen again from the other side: nothing new, nothing doubled.
    assert not group_together("B", close, [("A", [mine])], 90)

    chosen = Outage(start=T0, announced=True)
    assert not group_together("E", chosen, [("A", [mine])], 90)


def test_new_fields_survive_storage_and_old_files_still_load() -> None:
    outage = Outage(
        start=T0, announced=False, end=T0 + 1, cause=Cause.NETWORK, wifi_signal=-80.0, together=["B"]
    )
    assert Outage.from_dict(outage.as_dict()) == outage
    raw = outage.as_dict()
    del raw["wifi_signal"], raw["together"]
    old = Outage.from_dict(raw)
    assert old.wifi_signal is None and old.together == []


def test_a_long_uptime_is_never_a_restart_however_late_it_is_read() -> None:
    # Seen on hardware: a 0.1 s loss just after Home Assistant started, on a
    # node up for 12 hours. Its uptime was read late twice in a row, which
    # moved the boot estimate by more than the margin.
    journal = NodeJournal("node")
    journal.on_connect(T0, "build")
    journal.on_sources(T0, SECONDS, True)
    journal.on_uptime(T0, 45_000.0, False)
    journal.on_disconnect(T0 + 60, False)
    journal.on_connect(T0 + 60.1, "build")
    closed = journal.on_sources(T0 + 60.1, SECONDS, True)
    journal.on_reset_reason(T0 + 60.2, "Reboot request from esphome.ota")
    for late in (T0 + 90, T0 + 95):
        closed = closed or journal.on_uptime(late, 45_000.0, False)
    assert closed is not None
    assert closed.reboot is Reboot.EXCLUDED and closed.cause is Cause.NETWORK
    assert closed.reset_reason is None


def test_a_restart_soon_after_boot_is_still_confirmed() -> None:
    journal = NodeJournal("node")
    journal.on_connect(T0, "build")
    journal.on_sources(T0, SECONDS, False)
    journal.on_uptime(T0, 45_000.0, False)
    journal.on_disconnect(T0 + 90, False)  # noticed late: it is already back
    journal.on_connect(T0 + 90.1, "build")
    journal.on_sources(T0 + 90.1, SECONDS, False)
    assert journal.on_uptime(T0 + 91, 70.0, False) is None
    closed = journal.on_uptime(T0 + 111, 90.0, False)
    assert closed is not None and closed.reboot is Reboot.CONFIRMED
