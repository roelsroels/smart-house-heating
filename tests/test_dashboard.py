"""Verify dashboard provenance, switch explanations and stale-data handling."""

import json
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock
from zoneinfo import ZoneInfo

import pytest
from homeassistant.components.recorder.db_schema import MAX_STATE_ATTRS_BYTES, StateAttributes
from homeassistant.config_entries import ConfigEntries
from homeassistant.const import EVENT_STATE_CHANGED
from homeassistant.core import Event, HomeAssistant, State
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er

from custom_components.smart_house_heating.const import DEFAULTS, DOMAIN
from custom_components.smart_house_heating.coordinator import HeatingCoordinator
from custom_components.smart_house_heating.dashboard import (
    build_dashboard_attributes,
    switch_moments,
)
from custom_components.smart_house_heating.models import (
    Forecast,
    PricePoint,
    Settings,
    WeatherPoint,
)
from custom_components.smart_house_heating.planner import Plan, PlanSlot, compute_snapshot
from custom_components.smart_house_heating.sensor import HeatingSensor

NOW = datetime(2026, 12, 2, 23, 30, tzinfo=UTC)
HOUR = NOW.replace(minute=0)


def slot(settings, index=0, electricity=0.2, gas=1.2, outside=8, estimated=False):
    snapshot = compute_snapshot(settings, electricity, gas, outside, 19.5)
    start = HOUR + timedelta(hours=index)
    return PlanSlot(
        start=start,
        end=start + timedelta(hours=1),
        strategy=snapshot.strategy,
        target_temperature=settings.target_temperature,
        electricity_price=electricity,
        gas_price=gas,
        outside_temperature=outside,
        cop=snapshot.cop,
        hp_heat_price=snapshot.hp_heat_price,
        gas_heat_price=snapshot.gas_heat_price,
        heat_demand_kw=snapshot.heat_demand_kw,
        hp_hourly_cost=snapshot.hp_hourly_cost,
        gas_hourly_cost=snapshot.gas_hourly_cost,
        gas_estimated=estimated,
        capacity_limited=snapshot.capacity_limited,
    )


def coordinator(settings=None, *, slots=None, inside=19.5, indoor_updated=NOW):
    settings = settings or Settings()
    if slots is None:
        slots = (slot(settings), slot(settings, 1, electricity=1.02), slot(settings, 2))
    return SimpleNamespace(
        settings=settings,
        options={**DEFAULTS, **settings.to_mapping(), "name": "Woonkamer"},
        forecast=Forecast((), (), (), NOW, NOW),
        plan=Plan(slots, "ready", NOW),
        indoor=lambda: (inside, indoor_updated),
        history=[],
        history_store=SimpleNamespace(async_save=AsyncMock()),
        controller=SimpleNamespace(armed=False, reason="advisory", recovery_pending=False),
        entry=SimpleNamespace(entry_id="zone-123"),
        hass=SimpleNamespace(data={}, states=SimpleNamespace(get=lambda _: None)),
        readiness=lambda now: {"ready": False, "issues": [], "warnings": []},
    )


def metrics(attributes):
    return {record["key"]: record for record in attributes["advanced_metrics"]}


def test_switches_explain_each_real_change_and_keep_offset_aware_midnight():
    data = build_dashboard_attributes(coordinator(), now=NOW)
    assert len(data["switches"]) == 2
    first, second = data["switches"]
    assert first["at"] == "2026-12-03T00:00:00+00:00"
    assert first["from"] == "hp" and first["to"] == "gas"
    assert first["reason_key"] == "gas_cheaper"
    assert first["electricity_trend"] == "rising"
    assert first["electricity_price"] == 1.02
    assert first["hp_heat_price"] > first["gas_heat_price"]
    assert second["reason_key"] == "hp_cheaper"
    assert second["electricity_trend"] == "falling"
    assert data["next_switch"] == first
    assert data["timezone"] == "Europe/Amsterdam"


def test_gas_switch_does_not_claim_rising_electricity_when_cold_reduces_cop():
    settings = Settings()
    previous = slot(settings, electricity=0.6, outside=15)
    current = slot(settings, 1, electricity=0.5, outside=-10)
    assert previous.strategy == "hp" and current.strategy == "gas"
    moment = switch_moments((previous, current))[0]
    assert moment["reason_key"] == "gas_cheaper"
    assert moment["electricity_trend"] == "falling"
    assert moment["cop"] == current.cop


def test_hybrid_switch_explains_capacity_shortfall():
    settings = replace(Settings(), heat_pump=replace(Settings().heat_pump, capacity_kw=1))
    previous = slot(settings, outside=16)
    current = slot(settings, 1, outside=8)
    assert previous.strategy == "hp" and current.strategy == "hybrid"
    moment = switch_moments((previous, current))[0]
    assert moment["reason_key"] == "capacity_support"
    assert moment["heat_demand_kw"] > settings.heat_pump.capacity_kw
    assert moment["capacity_limited"]
    assert moment["electricity_trend"] == "unchanged"


def test_tie_is_distinct_from_claiming_gas_is_strictly_cheaper():
    settings = Settings()
    previous = slot(settings)
    current = replace(slot(settings, 1), strategy="gas", hp_hourly_cost=0.5, gas_hourly_cost=0.5)
    assert switch_moments((previous, current))[0]["reason_key"] == "cost_tie"


def test_missing_electricity_trend_stays_unknown_and_gaps_are_not_switches():
    settings = Settings()
    previous = replace(slot(settings), electricity_price=None)
    current = slot(settings, 1, electricity=1.02)
    assert switch_moments((previous, current))[0]["electricity_trend"] == "unknown"
    assert (
        switch_moments((previous, replace(current, start=current.start + timedelta(minutes=1))))
        == []
    )


def test_constant_or_short_plan_does_not_invent_next_switch():
    item = coordinator(slots=(slot(Settings()),))
    data = build_dashboard_attributes(item, now=NOW)
    assert data["switches"] == []
    assert data["next_switch"] is None
    assert len(data["slots"]) == 1
    assert metrics(data)["plan_coverage_hours"]["value"] == 1


def test_advanced_metrics_reflect_current_inputs_and_example_profiles():
    data = build_dashboard_attributes(coordinator(), now=NOW)
    values = metrics(data)
    assert values["electricity_price"]["value"] == 0.2
    assert values["electricity_price"]["origin"] == "live"
    assert values["inside_temperature"]["value"] == 19.5
    assert values["inside_temperature"]["origin"] == "live"
    assert values["outside_temperature"]["origin"] == "estimated"
    assert values["target_temperature"]["value"] == 20
    assert values["heat_pump_model"]["value"] == "Mitsubishi SCM40ZS-W"
    assert values["boiler_model"]["value"] == "Intergas 28/24A"
    assert values["boiler_efficiency"]["value"] == 90
    assert values["boiler_efficiency"]["unit"] == "%"
    assert values["heat_loss_w_m2"]["unit"] == "W/m²"
    assert values["heat_loss_w_m2"]["detail"] == "heat_loss_reference_20c"
    assert values["heat_pump_model"]["origin"] == "profile"
    assert values["cop"]["origin"] == "calculated"
    assert values["prices_updated_at"]["value"] == NOW.isoformat()
    json.dumps(data, allow_nan=False)


def test_custom_profiles_and_room_changes_flow_into_advanced_metrics():
    settings = replace(
        Settings(),
        room_area_m2=42,
        heat_pump=replace(
            Settings().heat_pump, name="Office airco", model="Custom HP", capacity_kw=2.7
        ),
        boiler=replace(Settings().boiler, model="Custom gas", efficiency=0.82),
    )
    data = build_dashboard_attributes(coordinator(settings), now=NOW)
    values = metrics(data)
    assert data["source_names"]["hp"] == "Office airco"
    assert data["source_profiles"]["hp"]["model"] == "Custom HP"
    assert data["source_profiles"]["hp"]["capacity_kw"] == 2.7
    assert values["boiler_efficiency"]["value"] == 82
    assert values["room_area_m2"]["value"] == 42


def test_advisory_manual_input_is_not_claimed_to_be_measured():
    item = coordinator(inside=None, indoor_updated=None)
    item.options["inside_temperature"] = 18.2
    data = build_dashboard_attributes(item, now=NOW)
    inside = metrics(data)["inside_temperature"]
    assert inside["value"] == 18.2
    assert inside["origin"] == "input"
    assert inside["detail"] == "advisory_temperature"
    assert data["current_inputs"]["indoor_updated_at"] is None


def test_old_indoor_sensor_is_labeled_estimated_and_gas_carry_is_explicit():
    item = coordinator(
        indoor_updated=NOW - timedelta(minutes=31), slots=(slot(Settings(), estimated=True),)
    )
    data = build_dashboard_attributes(item, now=NOW)
    assert metrics(data)["inside_temperature"]["origin"] == "estimated"
    assert metrics(data)["inside_temperature"]["detail"] == "indoor_sensor_stale"
    assert metrics(data)["gas_price"]["origin"] == "estimated"
    assert metrics(data)["gas_price"]["detail"] == "gas_tariff_carried"


def rebuildable_coordinator(**kwargs):
    item = coordinator(**kwargs)
    item.time_zone = ZoneInfo(item.settings.timezone)
    item.options["price_source"] = "energyzero"
    item.forecast = Forecast(
        (PricePoint(HOUR, HOUR + timedelta(hours=1), 0.2),),
        (PricePoint(HOUR, HOUR + timedelta(hours=1), 1.2),),
        (WeatherPoint(HOUR, HOUR + timedelta(hours=1), 8),),
        NOW,
        NOW,
    )
    return item


async def test_indoor_metric_keeps_exact_input_when_sensor_changes_after_plan_generation():
    item = rebuildable_coordinator()
    await HeatingCoordinator._rebuild(item, NOW)
    item.indoor = lambda: (22.5, NOW + timedelta(seconds=1))
    data = build_dashboard_attributes(item, now=NOW + timedelta(seconds=1))
    assert data["inside_temperature"] == 19.5
    assert data["current_inputs"]["indoor_updated_at"] == NOW.isoformat()
    assert metrics(data)["inside_temperature"]["origin"] == "live"
    assert metrics(data)["heat_demand_kw"]["value"] == pytest.approx(2.075)
    assert item.planning_inputs["generated_at"] == item.plan.generated_at


async def test_indoor_snapshot_preserves_stale_provenance_at_generation():
    reported = NOW - timedelta(minutes=31)
    item = rebuildable_coordinator(indoor_updated=reported)
    await HeatingCoordinator._rebuild(item, NOW)
    item.indoor = lambda: (20.5, NOW)
    data = build_dashboard_attributes(item, now=NOW)
    assert metrics(data)["inside_temperature"]["value"] == 19.5
    assert metrics(data)["inside_temperature"]["origin"] == "estimated"
    assert data["current_inputs"]["indoor_updated_at"] == reported.isoformat()


async def test_advisory_snapshot_retains_the_manual_value_used_by_the_calculation():
    item = rebuildable_coordinator(inside=None, indoor_updated=None)
    item.options["inside_temperature"] = 18.2
    await HeatingCoordinator._rebuild(item, NOW)
    item.options["inside_temperature"] = 21.7
    data = build_dashboard_attributes(item, now=NOW)
    assert metrics(data)["inside_temperature"]["value"] == 18.2
    assert metrics(data)["inside_temperature"]["origin"] == "input"
    assert data["current_inputs"]["indoor_updated_at"] is None


def test_snapshot_from_another_generation_is_not_mixed_into_current_plan():
    item = coordinator()
    item.planning_inputs = {
        "inside_temperature": 12,
        "origin": "input",
        "reported_at": None,
        "generated_at": NOW - timedelta(minutes=1),
    }
    data = build_dashboard_attributes(item, now=NOW)
    assert metrics(data)["inside_temperature"]["value"] == 19.5


@pytest.mark.parametrize("gas", [0, -0.5])
def test_break_even_cop_does_not_divide_by_zero_or_mislead_for_negative_gas(gas):
    item = coordinator(slots=(slot(Settings(), gas=gas),))
    values = metrics(build_dashboard_attributes(item, now=NOW))
    assert values["break_even_cop"]["value"] is None
    assert values["break_even_cop"]["origin"] == "unavailable"


@pytest.mark.parametrize("stale", ["prices", "weather", "hour_boundary", "future_price"])
def test_stale_cached_plan_clears_current_values_and_retains_inspectable_profiles(stale):
    item = coordinator()
    now = NOW
    if stale == "prices":
        item.forecast = replace(item.forecast, prices_fetched_at=NOW - timedelta(hours=2))
    elif stale == "weather":
        item.forecast = replace(item.forecast, weather_fetched_at=NOW - timedelta(hours=2))
    elif stale == "future_price":
        item.forecast = replace(item.forecast, prices_fetched_at=NOW + timedelta(minutes=6))
    else:
        now = HOUR + timedelta(hours=1)
    data = build_dashboard_attributes(item, now=now)
    assert data["status"] == "stale_plan"
    assert data["slots"] == []
    assert data["switches"] == []
    assert data["next_switch"] is None
    assert metrics(data)["electricity_price"]["value"] is None
    assert metrics(data)["inside_temperature"]["origin"] == "unavailable"
    assert metrics(data)["cop"]["value"] is None
    assert data["source_profiles"]["hp"]["model"] == "Mitsubishi SCM40ZS-W"


def test_no_plan_or_gap_status_remains_explicit_without_manual_price_substitution():
    item = coordinator(slots=())
    item.plan = Plan((), "missing_electricity", NOW)
    data = build_dashboard_attributes(item, now=NOW)
    assert data["status"] == "missing_electricity"
    assert data["current_inputs"]["electricity_price"] is None
    assert data["control"]["entity_id"] is None
    assert data["control"]["status"] == "advisory"


def test_uninitialized_provider_times_are_unavailable_not_year_one_live_updates():
    item = coordinator(slots=())
    never = datetime.min.replace(tzinfo=UTC)
    item.forecast = Forecast((), (), (), never, never)
    data = build_dashboard_attributes(item, now=NOW)
    assert data["data_timestamps"] == {"prices": None, "weather": None}
    assert data["data_valid_until"] is None
    assert metrics(data)["prices_updated_at"]["value"] is None
    assert metrics(data)["prices_updated_at"]["origin"] == "unavailable"


def test_extra_attributes_are_whitelisted_and_recording_excludes_large_tables():
    item = coordinator()
    item.options["unrelated_secret"] = "never expose this option"
    data = build_dashboard_attributes(item, now=NOW)
    assert "never expose this option" not in json.dumps(data)
    assert {
        "slots",
        "switches",
        "advanced_metrics",
        "advisory_slots",
        "advisory_metrics",
        "source_profiles",
        "current_inputs",
    } <= HeatingSensor._unrecorded_attributes


def test_full_advisory_remains_live_without_discarding_recorder_attributes():
    settings = Settings()
    item = coordinator(settings, slots=tuple(slot(settings, index) for index in range(24)))
    item.last_advice = item.plan
    attributes = build_dashboard_attributes(item, now=NOW)
    state = State(
        "sensor.forward_plan",
        "24",
        attributes,
        state_info={"unrecorded_attributes": HeatingSensor._unrecorded_attributes},
    )
    event = Event(EVENT_STATE_CHANGED, {"entity_id": state.entity_id, "new_state": state})

    encoded = StateAttributes.shared_attrs_bytes_from_event(event, None)
    recorded = json.loads(encoded)
    assert len(encoded) < MAX_STATE_ATTRS_BYTES
    assert recorded["zone_name"] == "Woonkamer"
    assert recorded["advisory_generated_at"] == NOW.isoformat()
    assert "advisory_slots" not in recorded and "advisory_metrics" not in recorded
    assert len(state.attributes["advisory_slots"]) == 24
    assert state.attributes["advisory_metrics"]


async def test_control_links_use_actual_renamed_registry_entities(tmp_path):
    hass = HomeAssistant(str(tmp_path))
    try:
        hass.config_entries = ConfigEntries(hass, {})
        await hass.config_entries.async_initialize()
        dr.async_setup(hass)
        await dr.async_load(hass, load_empty=True)
        await er.async_load(hass, load_empty=True)
        registry = er.async_get(hass)
        switch = registry.async_get_or_create(
            "switch",
            DOMAIN,
            "zone-123_automatic_control",
            suggested_object_id="renamed_heating_enable",
        )
        status = registry.async_get_or_create(
            "sensor",
            DOMAIN,
            "zone-123_control_status",
            suggested_object_id="renamed_heating_status",
        )
        item = coordinator()
        item.hass = hass
        data = build_dashboard_attributes(item, now=NOW)
        assert data["control"]["entity_id"] == switch.entity_id
        assert data["control"]["status_entity_id"] == status.entity_id
    finally:
        await hass.async_stop(force=True)
