"""Exercise ownership, interlocks and recovery without a live installation."""

import asyncio
from copy import deepcopy
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest

from custom_components.smart_house_heating.controller import ClimateSnapshot, SafeController

NOW = datetime(2026, 12, 2, 12, tzinfo=UTC)


class FakeAdapter:
    def __init__(self):
        self.states = {
            "climate.boiler": ClimateSnapshot("climate.boiler", "heat", 19.0, target_step=0.5),
            "climate.heat_pump": ClimateSnapshot(
                "climate.heat_pump", "heat", 18.0, target_step=0.5
            ),
        }
        self.writes = []
        self.persisted = {"version": 1, "owned": {}}
        self.fail_writes = set()
        self.fail_save = False
        self.acknowledge = True
        self.after_save = None

    async def read(self, entity_id):
        return self.states.get(entity_id)

    async def write(self, entity_id, target_temperature):
        # A recoverable record must exist before any actual thermostat command.
        assert entity_id in self.persisted["owned"]
        self.writes.append((entity_id, target_temperature))
        if entity_id in self.fail_writes:
            raise RuntimeError("synthetic device error")
        if self.acknowledge:
            self.states[entity_id] = replace(
                self.states[entity_id], target_temperature=target_temperature
            )

    async def save_journal(self, journal):
        if self.fail_save:
            raise OSError("synthetic disk error")
        self.persisted = deepcopy(journal)
        await asyncio.sleep(0)
        if self.after_save:
            callback, self.after_save = self.after_save, None
            callback()


def cycle_values(**changes):
    values = {
        "now": NOW,
        "mapped_entities": ["climate.boiler", "climate.heat_pump"],
        "selected_entities": ["climate.heat_pump"],
        "target_temperature": 21.0,
        "setback_temperature": 16.0,
        "min_temperature": 10.0,
        "max_temperature": 24.0,
        "prices_fresh": True,
        "indoor_temperature": 19.0,
        "indoor_updated_at": NOW,
    }
    values.update(changes)
    return values


def run(test):
    asyncio.run(test())


def test_advisory_and_explicit_arm():
    async def scenario():
        adapter = FakeAdapter()
        controller = SafeController(adapter)
        await controller.async_cycle(**cycle_values())
        assert not controller.armed
        assert adapter.writes == []
        await controller.async_arm()
        await controller.async_cycle(**cycle_values())
        assert controller.armed and controller.reason == "controlled"
        assert adapter.writes == [("climate.boiler", 16.0), ("climate.heat_pump", 21.0)]
        assert "armed" not in controller.journal
        assert controller.journal["owned"]["climate.boiler"]["original"] == 19

    run(scenario)


def test_pause_restores_only_owned_setpoints():
    async def scenario():
        adapter = FakeAdapter()
        controller = SafeController(adapter)
        await controller.async_arm()
        await controller.async_cycle(**cycle_values())
        await controller.async_disarm(now=NOW)
        assert not controller.armed and not controller.recovery_pending
        assert adapter.states["climate.boiler"].target_temperature == 19
        assert adapter.states["climate.heat_pump"].target_temperature == 18
        assert adapter.persisted["owned"] == {}

    run(scenario)


def test_manual_change_is_never_overwritten_and_releases_other_source():
    async def scenario():
        adapter = FakeAdapter()
        controller = SafeController(adapter)
        await controller.async_arm()
        await controller.async_cycle(**cycle_values())
        manual = replace(adapter.states["climate.heat_pump"], target_temperature=22)
        adapter.states[manual.entity_id] = manual
        await controller.async_external_change(manual, now=NOW)
        assert not controller.armed and controller.reason == "manual_override"
        assert adapter.states[manual.entity_id].target_temperature == 22
        assert adapter.states["climate.boiler"].target_temperature == 19
        assert (manual.entity_id, 18) not in adapter.writes

    run(scenario)


def test_manual_mode_change_is_never_overwritten():
    async def scenario():
        adapter = FakeAdapter()
        controller = SafeController(adapter)
        await controller.async_arm()
        await controller.async_cycle(**cycle_values())
        snapshot = replace(adapter.states["climate.heat_pump"], hvac_mode="off")
        adapter.states[snapshot.entity_id] = snapshot
        await controller.async_external_change(snapshot, now=NOW)
        assert not controller.armed
        assert adapter.states[snapshot.entity_id].hvac_mode == "off"
        assert adapter.states[snapshot.entity_id].target_temperature == 21

    run(scenario)


def test_manual_change_of_unchanged_unowned_thermostat_still_disarms():
    async def scenario():
        adapter = FakeAdapter()
        controller = SafeController(adapter)
        adapter.states["climate.boiler"] = replace(
            adapter.states["climate.boiler"], target_temperature=16
        )
        await controller.async_arm()
        await controller.async_cycle(**cycle_values())
        assert "climate.boiler" not in controller.journal["owned"]
        manual = replace(adapter.states["climate.boiler"], target_temperature=20)
        adapter.states[manual.entity_id] = manual
        await controller.async_external_change(manual, now=NOW)
        assert not controller.armed and controller.reason == "manual_override"
        assert adapter.states[manual.entity_id].target_temperature == 20
        assert adapter.states["climate.heat_pump"].target_temperature == 18

    run(scenario)


def test_periodic_cycle_detects_missed_external_event_on_unowned_thermostat():
    async def scenario():
        adapter = FakeAdapter()
        controller = SafeController(adapter)
        adapter.states["climate.boiler"] = replace(
            adapter.states["climate.boiler"], target_temperature=16
        )
        await controller.async_arm()
        await controller.async_cycle(**cycle_values())
        adapter.states["climate.boiler"] = replace(
            adapter.states["climate.boiler"], target_temperature=20
        )
        await controller.async_cycle(**cycle_values())
        assert not controller.armed and controller.reason == "manual_override"
        assert adapter.states["climate.boiler"].target_temperature == 20

    run(scenario)


@pytest.mark.parametrize(
    "changes,reason",
    [
        ({"prices_fresh": False}, "missing_or_stale_prices"),
        ({"indoor_temperature": None}, "missing_indoor_temperature"),
        ({"indoor_updated_at": NOW - timedelta(seconds=1801)}, "stale_indoor_temperature"),
        ({"indoor_updated_at": NOW + timedelta(minutes=1)}, "stale_indoor_temperature"),
        ({"indoor_temperature": 24}, "indoor_temperature_limit"),
        ({"indoor_temperature": 9}, "indoor_temperature_limit"),
        ({"target_temperature": 25}, "invalid_temperature_limits"),
        ({"setback_temperature": 9}, "invalid_temperature_limits"),
        ({"setback_temperature": 22}, "invalid_temperature_limits"),
        ({"max_temperature": float("nan")}, "invalid_temperature_limits"),
        ({"mapped_entities": []}, "invalid_mapping"),
        ({"mapped_entities": ["switch.boiler"]}, "invalid_mapping"),
        ({"mapped_entities": ["climate.boiler", "climate.boiler"]}, "invalid_mapping"),
        ({"selected_entities": ["climate.other"]}, "invalid_mapping"),
        ({"selected_entities": [{"entity_id": "climate.boiler"}]}, "invalid_mapping"),
    ],
)
def test_invalid_inputs_disarm_and_restore(changes, reason):
    async def scenario():
        adapter = FakeAdapter()
        controller = SafeController(adapter)
        await controller.async_arm()
        await controller.async_cycle(**cycle_values())
        await controller.async_cycle(**cycle_values(**changes))
        assert not controller.armed and controller.reason == reason
        assert adapter.states["climate.boiler"].target_temperature == 19
        assert adapter.states["climate.heat_pump"].target_temperature == 18

    run(scenario)


@pytest.mark.parametrize(
    "snapshot_changes",
    [
        {"hvac_mode": "auto"},
        {"hvac_mode": "cool"},
        {"temperature_unit": "°F"},
        {"target_temperature": None},
        {"target_temperature": float("inf")},
        {"available": False},
        {"min_temperature": 20},
        {"max_temperature": 17},
    ],
)
def test_unsafe_thermostats_never_receive_commands(snapshot_changes):
    async def scenario():
        adapter = FakeAdapter()
        adapter.states["climate.heat_pump"] = replace(
            adapter.states["climate.heat_pump"], **snapshot_changes
        )
        controller = SafeController(adapter)
        await controller.async_arm()
        await controller.async_cycle(**cycle_values())
        assert not controller.armed
        assert adapter.writes == []

    run(scenario)


def test_source_dwell_and_schedule_stop():
    async def scenario():
        adapter = FakeAdapter()
        controller = SafeController(adapter, min_dwell_seconds=900)
        await controller.async_arm()
        await controller.async_cycle(**cycle_values())
        initial = list(adapter.writes)
        later = NOW + timedelta(minutes=1)
        await controller.async_arm()  # Repeated arm cannot reset dwell.
        await controller.async_cycle(
            **cycle_values(now=later, indoor_updated_at=later, selected_entities=["climate.boiler"])
        )
        assert controller.reason == "minimum_dwell"
        assert adapter.writes == initial
        await controller.async_cycle(
            **cycle_values(now=later, indoor_updated_at=later, selected_entities=[])
        )
        assert adapter.states["climate.heat_pump"].target_temperature == 16
        assert controller.reason == "controlled"

    run(scenario)


def test_source_switch_lowers_previous_before_raising_next():
    async def scenario():
        adapter = FakeAdapter()
        controller = SafeController(adapter, min_dwell_seconds=900)
        await controller.async_arm()
        await controller.async_cycle(**cycle_values())
        later = NOW + timedelta(minutes=15)
        await controller.async_cycle(
            **cycle_values(now=later, indoor_updated_at=later, selected_entities=["climate.boiler"])
        )
        assert adapter.writes[-2:] == [("climate.heat_pump", 16.0), ("climate.boiler", 21.0)]

    run(scenario)


def test_dwell_retains_source_but_applies_lower_current_schedule_temperature():
    async def scenario():
        adapter = FakeAdapter()
        controller = SafeController(adapter, min_dwell_seconds=900)
        await controller.async_arm()
        await controller.async_cycle(**cycle_values())
        later = NOW + timedelta(minutes=1)
        await controller.async_cycle(
            **cycle_values(
                now=later,
                indoor_updated_at=later,
                selected_entities=["climate.boiler"],
                target_temperature=19,
            )
        )
        assert controller.reason == "minimum_dwell"
        assert adapter.states["climate.heat_pump"].target_temperature == 19
        assert adapter.states["climate.boiler"].target_temperature == 16
        later = NOW + timedelta(minutes=15)
        await controller.async_cycle(
            **cycle_values(
                now=later,
                indoor_updated_at=later,
                selected_entities=["climate.boiler"],
                target_temperature=19,
            )
        )
        assert adapter.states["climate.boiler"].target_temperature == 19
        assert adapter.states["climate.heat_pump"].target_temperature == 16

    run(scenario)


def test_restart_recovers_without_rearming():
    async def scenario():
        adapter = FakeAdapter()
        controller = SafeController(adapter)
        await controller.async_arm()
        await controller.async_cycle(**cycle_values())
        rebooted = SafeController(adapter, deepcopy(adapter.persisted))
        assert not await rebooted.async_arm()
        await rebooted.async_recover(now=NOW)
        assert not rebooted.armed and not rebooted.recovery_pending
        assert adapter.states["climate.boiler"].target_temperature == 19
        assert adapter.states["climate.heat_pump"].target_temperature == 18

    run(scenario)


def test_restart_leaves_external_target_alone():
    async def scenario():
        adapter = FakeAdapter()
        controller = SafeController(adapter)
        await controller.async_arm()
        await controller.async_cycle(**cycle_values())
        adapter.states["climate.boiler"] = replace(
            adapter.states["climate.boiler"], target_temperature=20
        )
        rebooted = SafeController(adapter, deepcopy(adapter.persisted))
        await rebooted.async_recover(now=NOW)
        assert adapter.states["climate.boiler"].target_temperature == 20
        assert adapter.states["climate.heat_pump"].target_temperature == 18

    run(scenario)


def test_write_failure_disarms_and_retains_uncertain_recovery():
    async def scenario():
        adapter = FakeAdapter()
        adapter.fail_writes.add("climate.heat_pump")
        controller = SafeController(adapter)
        await controller.async_arm()
        await controller.async_cycle(**cycle_values())
        assert not controller.armed and controller.reason == "control_error"
        assert controller.recovery_pending
        assert "climate.heat_pump" in adapter.persisted["owned"]
        assert adapter.states["climate.boiler"].target_temperature == 19
        adapter.fail_writes.clear()
        later = NOW + timedelta(minutes=1)
        await controller.async_cycle(**cycle_values(now=later, indoor_updated_at=later))
        assert not controller.recovery_pending and not controller.armed

    run(scenario)


def test_persistence_failure_prevents_control_write():
    async def scenario():
        adapter = FakeAdapter()
        adapter.fail_save = True
        controller = SafeController(adapter)
        await controller.async_arm()
        await controller.async_cycle(**cycle_values())
        assert not controller.armed and controller.reason == "control_error"
        assert adapter.writes == []

    run(scenario)


def test_no_overwrite_when_target_changes_during_journal_write():
    async def scenario():
        adapter = FakeAdapter()
        adapter.after_save = lambda: adapter.states.update(
            {"climate.boiler": replace(adapter.states["climate.boiler"], target_temperature=22)}
        )
        controller = SafeController(adapter)
        await controller.async_arm()
        await controller.async_cycle(**cycle_values())
        assert not controller.armed and adapter.writes == []
        assert adapter.states["climate.boiler"].target_temperature == 22

    run(scenario)


def test_nonreentrant_cycles_do_not_issue_duplicate_commands():
    async def scenario():
        adapter = FakeAdapter()
        controller = SafeController(adapter)
        await controller.async_arm()
        await asyncio.gather(
            controller.async_cycle(**cycle_values()),
            controller.async_cycle(**cycle_values()),
        )
        assert len(adapter.writes) == 2

    run(scenario)


def test_unavailable_entity_retains_journal_until_recovery():
    async def scenario():
        adapter = FakeAdapter()
        controller = SafeController(adapter)
        await controller.async_arm()
        await controller.async_cycle(**cycle_values())
        adapter.states["climate.heat_pump"] = replace(
            adapter.states["climate.heat_pump"], available=False
        )
        await controller.async_disarm(now=NOW)
        assert controller.recovery_pending
        adapter.states["climate.heat_pump"] = replace(
            adapter.states["climate.heat_pump"], available=True
        )
        await controller.async_cycle(**cycle_values())
        assert not controller.recovery_pending
        assert adapter.states["climate.heat_pump"].target_temperature == 18

    run(scenario)


def test_restore_retains_journal_until_actual_acknowledgement():
    async def scenario():
        adapter = FakeAdapter()
        controller = SafeController(adapter)
        await controller.async_arm()
        await controller.async_cycle(**cycle_values())
        adapter.acknowledge = False
        await controller.async_disarm(now=NOW)
        assert controller.recovery_pending
        assert all(item["restoring"] for item in controller.journal["owned"].values())
        adapter.states["climate.boiler"] = replace(
            adapter.states["climate.boiler"], target_temperature=19
        )
        adapter.states["climate.heat_pump"] = replace(
            adapter.states["climate.heat_pump"], target_temperature=18
        )
        await controller.async_cycle(**cycle_values())
        assert not controller.recovery_pending

    run(scenario)


def test_expected_delayed_acknowledgement_is_not_manual_override():
    async def scenario():
        adapter = FakeAdapter()
        adapter.acknowledge = False
        controller = SafeController(adapter)
        await controller.async_arm()
        await controller.async_cycle(**cycle_values())
        for snapshot in adapter.states.values():
            await controller.async_external_change(snapshot, now=NOW)
        assert controller.armed
        await controller.async_external_change(
            adapter.states["climate.boiler"], now=NOW + timedelta(seconds=31)
        )
        assert not controller.armed

    run(scenario)


@pytest.mark.parametrize(
    "journal",
    [
        {"version": 99, "owned": {}},
        {"version": 1, "owned": {"switch.heater": {}}},
        {"version": 1, "owned": {"climate.a": {"original": float("nan")}}},
    ],
)
def test_corrupt_journal_never_becomes_control(journal):
    with pytest.raises(ValueError):
        SafeController(FakeAdapter(), journal)


class AutonomousAdapter(FakeAdapter):
    def __init__(self):
        super().__init__()
        self.mode_writes = []
        self.states = {
            key: replace(
                value, hvac_mode="off", target_temperature=None, hvac_modes=("heat", "off")
            )
            for key, value in self.states.items()
        }

    async def write_state(self, entity_id, mode, target):
        assert entity_id in self.persisted["owned"]
        self.mode_writes.append((entity_id, mode, target))
        if entity_id in self.fail_writes:
            raise RuntimeError("synthetic mode error")
        if self.acknowledge:
            self.states[entity_id] = replace(
                self.states[entity_id],
                hvac_mode=mode,
                target_temperature=target,
                command_owned=True,
            )


def test_autonomous_starts_off_source_and_stops_previous_before_switching():
    async def scenario():
        adapter = AutonomousAdapter()
        controller = SafeController(adapter, autonomous=True)
        await controller.async_arm()
        await controller.async_cycle(**cycle_values())
        assert adapter.mode_writes == [("climate.heat_pump", "heat", 21)]
        assert controller.journal["version"] == 2
        assert controller.journal["owned"]["climate.heat_pump"]["original_mode"] == "off"
        later = NOW + timedelta(minutes=16)
        await controller.async_cycle(
            **cycle_values(now=later, indoor_updated_at=later, selected_entities=["climate.boiler"])
        )
        assert adapter.mode_writes[-2:] == [
            ("climate.heat_pump", "off", None),
            ("climate.boiler", "heat", 21),
        ]
        assert controller.armed

    run(scenario)


def test_autonomous_pause_and_restart_restore_original_modes_and_active_targets():
    async def scenario():
        for restart in (False, True):
            adapter = AutonomousAdapter()
            adapter.states["climate.boiler"] = replace(
                adapter.states["climate.boiler"], hvac_mode="heat", target_temperature=19
            )
            controller = SafeController(adapter, autonomous=True)
            await controller.async_arm()
            await controller.async_cycle(**cycle_values())
            if restart:
                controller = SafeController(adapter, journal=controller.journal, autonomous=True)
                await controller.async_recover(now=NOW + timedelta(seconds=31))
            else:
                await controller.async_disarm(now=NOW)
            assert not controller.armed
            assert adapter.states["climate.heat_pump"].hvac_mode == "off"
            assert adapter.states["climate.boiler"].hvac_mode == "heat"
            assert adapter.states["climate.boiler"].target_temperature == 19
            assert not controller.recovery_pending

    run(scenario)


def test_autonomous_hybrid_and_manual_off_preserve_user_change():
    async def scenario():
        adapter = AutonomousAdapter()
        controller = SafeController(adapter, autonomous=True)
        await controller.async_arm()
        await controller.async_cycle(**cycle_values(selected_entities=list(adapter.states)))
        assert all(state.hvac_mode == "heat" for state in adapter.states.values())
        manual = replace(
            adapter.states["climate.heat_pump"],
            hvac_mode="off",
            target_temperature=None,
            command_owned=False,
        )
        adapter.states[manual.entity_id] = manual
        await controller.async_external_change(manual, now=NOW, manual_command=True)
        assert not controller.armed and controller.reason == "manual_override"
        assert all(state.hvac_mode == "off" for state in adapter.states.values())

    run(scenario)


def test_autonomous_accepts_optional_step_but_requires_reported_bounds_and_modes():
    async def scenario():
        adapter = AutonomousAdapter()
        adapter.states["climate.heat_pump"] = replace(
            adapter.states["climate.heat_pump"], target_step=None
        )
        controller = SafeController(adapter, autonomous=True)
        await controller.async_arm()
        await controller.async_cycle(**cycle_values())
        assert controller.armed
        await controller.async_disarm(now=NOW)
        adapter.states["climate.heat_pump"] = replace(
            adapter.states["climate.heat_pump"], min_temperature=None
        )
        await controller.async_arm()
        before = len(adapter.mode_writes)
        await controller.async_cycle(**cycle_values())
        assert not controller.armed and len(adapter.mode_writes) == before

    run(scenario)


def test_timeout_stop_intent_never_restores_heat_even_after_restart():
    async def scenario():
        adapter = AutonomousAdapter()
        controller = SafeController(adapter, autonomous=True)
        await controller.async_arm()
        await controller.async_cycle(**cycle_values())
        adapter.fail_writes.add("climate.heat_pump")
        await controller.async_stop_sources(
            ["climate.boiler", "climate.heat_pump"], "temperature_timeout_off", now=NOW
        )
        assert not controller.armed
        assert controller.journal["owned"]["climate.heat_pump"]["stop_only"]
        adapter.fail_writes.clear()
        restarted = SafeController(adapter, journal=controller.journal, autonomous=True)
        await restarted.async_recover(now=NOW + timedelta(minutes=1))
        assert all(state.hvac_mode == "off" for state in adapter.states.values())
        assert not restarted.armed and not restarted.recovery_pending

    run(scenario)


def test_functional_test_exercises_modes_and_two_targets_and_restores():
    async def scenario():
        adapter = AutonomousAdapter()
        controller = SafeController(adapter, autonomous=True)
        original = dict(adapter.states)
        report = await controller.async_test_sources(list(adapter.states), 21, 10, 24)
        assert all(
            adapter.states[eid].hvac_mode == state.hvac_mode
            and adapter.states[eid].target_temperature == state.target_temperature
            for eid, state in original.items()
        )
        assert sum("acknowledged" in line for line in report) == 8
        assert not controller.armed and not controller.recovery_pending
        adapter.writes.clear()
        await controller.async_arm()
        report = await controller.async_test_sources(list(adapter.states), 21, 10, 24)
        assert "Pause" in report[0] and not adapter.writes

    run(scenario)


def test_timeout_keeps_off_intent_while_an_earlier_heat_command_can_arrive_late():
    async def scenario():
        adapter = AutonomousAdapter()
        adapter.acknowledge = False
        controller = SafeController(adapter, autonomous=True)
        await controller.async_arm()
        await controller.async_cycle(**cycle_values())
        await controller.async_stop_sources(
            ["climate.boiler", "climate.heat_pump"], "temperature_timeout_off", now=NOW
        )
        assert controller.journal["owned"]["climate.heat_pump"]["hold_stop"]
        adapter.states["climate.heat_pump"] = replace(
            adapter.states["climate.heat_pump"],
            hvac_mode="heat",
            target_temperature=21,
            command_owned=True,
        )
        adapter.acknowledge = True
        await controller.async_recover(now=NOW + timedelta(seconds=5))
        assert adapter.states["climate.heat_pump"].hvac_mode == "off"
        await controller.async_recover(now=NOW + timedelta(seconds=31))
        assert not controller.recovery_pending and not controller.armed

    run(scenario)


def test_functional_test_preserves_external_change_and_reports_no_acknowledgement():
    async def scenario():
        adapter = AutonomousAdapter()
        controller = SafeController(adapter, autonomous=True)
        original_write = adapter.write_state

        async def change_externally(eid, mode, target):
            await original_write(eid, mode, target)
            if mode == "heat":
                adapter.states[eid] = replace(
                    adapter.states[eid], target_temperature=23, command_owned=False
                )
                controller.test_manual_entities.add(eid)

        adapter.write_state = change_externally
        report = await controller.async_test_sources(["climate.heat_pump"], 21, 10, 24)
        assert any("failed" in line for line in report)
        assert adapter.states["climate.heat_pump"].target_temperature == 23
        assert not controller.recovery_pending and not controller.armed

        adapter = AutonomousAdapter()
        adapter.acknowledge = False
        controller = SafeController(adapter, autonomous=True)
        report = await controller.async_test_sources(
            ["climate.heat_pump"], 21, 10, 24, acknowledgement_seconds=0.01
        )
        assert any("TimeoutError" in line for line in report)
        assert not controller.armed and not controller.testing

    run(scenario)


def test_default_dwell_does_not_delay_planned_autonomous_source_change():
    async def scenario():
        adapter = AutonomousAdapter()
        controller = SafeController(adapter, autonomous=True)
        await controller.async_arm()
        await controller.async_cycle(**cycle_values())
        assert adapter.states["climate.heat_pump"].hvac_mode == "heat"
        later = NOW + timedelta(minutes=1)
        await controller.async_cycle(
            **cycle_values(now=later, indoor_updated_at=later, selected_entities=["climate.boiler"])
        )
        assert controller.armed and controller.reason == "controlled"
        assert adapter.mode_writes[-2:] == [
            ("climate.heat_pump", "off", None),
            ("climate.boiler", "heat", 21.0),
        ]

    run(scenario)
