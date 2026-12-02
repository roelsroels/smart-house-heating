"""Exercise the HA adapter with real HA states/services, without any devices."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from homeassistant.components.climate import ClimateEntityFeature
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import Context, HomeAssistant

from custom_components.smart_house_heating.config_flow import validate_config
from custom_components.smart_house_heating.coordinator import HeatingCoordinator
from custom_components.smart_house_heating.models import WeatherPoint
from custom_components.smart_house_heating.sensor import HeatingSensor
from custom_components.smart_house_heating.switch import AutomaticControlSwitch


@pytest.fixture
async def environment(tmp_path):
    hass = HomeAssistant(str(tmp_path))
    now = datetime.now(UTC)
    start = now.replace(minute=0, second=0, microsecond=0)
    prices = [
        {
            "start": (start + timedelta(hours=i)).isoformat(),
            "end": (start + timedelta(hours=i + 1)).isoformat(),
            "price": 0.20,
        }
        for i in range(24)
    ]
    hass.states.async_set(
        "sensor.electricity", "0.20", {"prices": prices, "unit_of_measurement": "EUR/kWh"}
    )
    hass.states.async_set("sensor.gas", "1.20", {"unit_of_measurement": "EUR/m³"})
    hass.states.async_set("sensor.room", "19", {"unit_of_measurement": "°C"})
    for entity_id, target in (("climate.hp", 19), ("climate.boiler", 18)):
        hass.states.async_set(
            entity_id,
            "heat",
            {
                "temperature": target,
                "min_temp": 5,
                "target_temp_step": 0.5,
                "max_temp": 35,
                "temperature_unit": "°C",
                "supported_features": ClimateEntityFeature.TARGET_TEMPERATURE,
            },
        )
    commands = []

    async def set_temperature(call):
        commands.append(call)
        state = hass.states.get(call.data["entity_id"])
        hass.states.async_set(
            state.entity_id,
            state.state,
            {**state.attributes, "temperature": call.data["temperature"]},
            context=call.context,
        )

    hass.services.async_register("climate", "set_temperature", set_temperature)
    options = validate_config(
        {
            "name": "Test zone",
            "electricity_price_entity_id": "sensor.electricity",
            "gas_price_entity_id": "sensor.gas",
            "prices_all_in_confirmed": True,
            "indoor_temperature_entity_id": "sensor.room",
            "heat_pump_entity_id": "climate.hp",
            "boiler_entity_id": "climate.boiler",
        }
    )
    entry = ConfigEntry(
        domain="smart_house_heating",
        title="Test zone",
        data=options,
        options={},
        source="user",
        version=1,
        minor_version=1,
        unique_id=None,
        discovery_keys={},
        subentries_data=[],
    )
    store = MagicMock()
    store.async_load = AsyncMock(return_value=None)
    store.async_save = AsyncMock()
    weather = tuple(
        WeatherPoint(start + timedelta(hours=i), start + timedelta(hours=i + 1), 8)
        for i in range(48)
    )
    with (
        patch("custom_components.smart_house_heating.coordinator.Store", return_value=store),
        patch(
            "custom_components.smart_house_heating.coordinator.async_get_clientsession",
            return_value=MagicMock(),
        ),
        patch(
            "custom_components.smart_house_heating.coordinator.fetch_weather",
            AsyncMock(return_value=weather),
        ),
    ):
        coordinator = HeatingCoordinator(hass, entry, options)
        await coordinator.async_initialize()
        try:
            yield hass, coordinator, commands, store, now
        finally:
            await coordinator.async_close()
            await coordinator.async_shutdown()
            await hass.async_stop(force=True)


async def test_setup_is_advisory_and_exposes_existing_ha_prices(environment):
    _, coordinator, commands, store, _ = environment
    assert commands == []
    store.async_save.assert_not_awaited()
    assert not AutomaticControlSwitch(coordinator).is_on
    sensor = HeatingSensor(coordinator, "plan_hours")
    assert sensor.native_value == 24
    assert len(sensor.extra_state_attributes["slots"]) == 24
    assert sensor.extra_state_attributes["price_source"] == "home_assistant"
    assert HeatingSensor(coordinator, "electricity_price").native_value == pytest.approx(0.20)
    assert (
        HeatingSensor(coordinator, "hp_heat_price").native_value
        < HeatingSensor(coordinator, "gas_heat_price").native_value
    )


async def test_arm_only_calls_set_temperature_then_restores(environment):
    hass, coordinator, commands, store, _ = environment
    await coordinator.async_arm(Context(user_id="example-user"))
    assert coordinator.controller.armed
    assert {(call.data["entity_id"], call.data["temperature"]) for call in commands} == {
        ("climate.hp", 20),
        ("climate.boiler", 16),
    }
    assert all(call.context.user_id == "example-user" for call in commands)
    assert all(set(call.data) == {"entity_id", "temperature"} for call in commands)
    store.async_save.assert_awaited()
    await coordinator.async_pause()
    assert not coordinator.controller.armed
    assert hass.states.get("climate.hp").attributes["temperature"] == 19
    assert hass.states.get("climate.boiler").attributes["temperature"] == 18
    assert hass.states.get("climate.hp").state == "heat"


async def test_stale_weather_releases_control_without_network(environment):
    hass, coordinator, _, _, now = environment
    await coordinator.async_arm()
    coordinator.forecast = replace(
        coordinator.forecast, weather_fetched_at=now - timedelta(hours=2)
    )
    await coordinator.async_tick(now)
    assert not coordinator.controller.armed
    assert coordinator.plan.status == "stale_weather"
    assert hass.states.get("climate.hp").attributes["temperature"] == 19


async def test_current_only_sensor_does_not_invent_tomorrow(environment):
    hass, coordinator, _, _, now = environment
    start = now.replace(minute=0, second=0, microsecond=0)
    state = hass.states.get("sensor.electricity")
    hass.states.async_set(
        state.entity_id,
        state.state,
        {
            **state.attributes,
            "valid_from": start.isoformat(),
            "valid_to": (start + timedelta(hours=1)).isoformat(),
        },
    )
    coordinator.options["electricity_price_attributes"] = ""
    await coordinator.async_tick(now)
    assert len(coordinator.plan.slots) == 1
    await coordinator.async_tick(now + timedelta(hours=1))
    assert not coordinator.plan.slots


async def test_missing_mapping_or_indoor_sensor_never_controls(environment):
    _, coordinator, commands, _, _ = environment
    coordinator.settings = replace(
        coordinator.settings,
        heat_pump=replace(coordinator.settings.heat_pump, climate_entity_id=None),
    )
    await coordinator.async_arm()
    assert not coordinator.controller.armed
    assert not commands


async def test_price_gap_or_unavailability_releases_control(environment):
    hass, coordinator, _, _, _ = environment
    await coordinator.async_arm()
    hass.states.async_set("sensor.electricity", "unavailable")
    await coordinator.async_tick()
    assert not coordinator.controller.armed
    assert not coordinator.plan.slots
    assert hass.states.get("climate.hp").attributes["temperature"] == 19


async def test_cloud_failure_does_not_prevent_advisory_setup(environment):
    _, coordinator, commands, _, _ = environment
    with patch(
        "custom_components.smart_house_heating.coordinator.fetch_weather",
        AsyncMock(side_effect=ValueError("offline")),
    ):
        await coordinator.async_refresh()
    assert coordinator.last_error == "ValueError"
    assert not coordinator.controller.armed
    assert commands == []


async def test_room_maximum_releases_to_original_thermostats(environment):
    hass, coordinator, _, _, _ = environment
    await coordinator.async_arm()
    hass.states.async_set("sensor.room", "24", {"unit_of_measurement": "°C"})
    await coordinator.async_tick()
    assert not coordinator.controller.armed
    assert coordinator.controller.reason == "indoor_temperature_limit"
    assert hass.states.get("climate.hp").attributes["temperature"] == 19


async def test_daily_gas_price_uses_independent_age_bound_and_is_labeled_estimated(environment):
    hass, coordinator, commands, _, now = environment
    gas = hass.states.get("sensor.gas")
    gas.last_reported = now - timedelta(hours=12)
    reported = gas.last_reported
    await coordinator.async_tick(now)
    assert (
        coordinator.forecast.prices_fetched_at
        == hass.states.get("sensor.electricity").last_reported
    )
    assert coordinator.plan.slots
    assert coordinator.plan.slots[0].gas_estimated is True
    assert coordinator.plan.slots[0].gas_price == pytest.approx(1.20)
    anchor = coordinator.forecast.gas[0].start
    assert anchor == reported.replace(minute=0, second=0, microsecond=0)
    # Rebuilding from the same HA state must not extend the gas tariff's age.
    await coordinator.async_tick(now + timedelta(minutes=30))
    assert coordinator.forecast.gas[0].start == anchor
    assert hass.states.get("sensor.gas").last_reported == reported
    await coordinator.async_arm()
    assert coordinator.controller.armed
    assert commands


async def test_gas_older_than_configured_carry_bound_never_controls(environment):
    hass, coordinator, commands, _, now = environment
    hass.states.get("sensor.gas").last_reported = now - timedelta(hours=37)
    await coordinator.async_tick(now)
    assert coordinator.plan.status == "missing_gas"
    assert not coordinator.plan.slots
    await coordinator.async_arm()
    assert not coordinator.controller.armed
    assert not commands


async def test_expired_gas_releases_control_to_original_thermostats(environment):
    hass, coordinator, _, _, now = environment
    await coordinator.async_arm()
    assert coordinator.controller.armed
    hass.states.get("sensor.gas").last_reported = now - timedelta(hours=37)
    await coordinator.async_tick(now)
    assert not coordinator.controller.armed
    assert coordinator.plan.status == "missing_gas"
    assert hass.states.get("climate.hp").attributes["temperature"] == 19
    assert hass.states.get("climate.boiler").attributes["temperature"] == 18


async def test_local_gas_carry_bound_is_configurable(environment):
    hass, coordinator, _, _, now = environment
    coordinator.settings = replace(coordinator.settings, max_gas_carry_hours=12)
    hass.states.get("sensor.gas").last_reported = now - timedelta(hours=13)
    await coordinator.async_tick(now)
    assert coordinator.plan.status == "missing_gas"
    assert not coordinator.plan.slots


async def test_fresh_daily_gas_does_not_hide_stale_electricity(environment):
    hass, coordinator, commands, _, now = environment
    hass.states.get("sensor.electricity").last_reported = now - timedelta(minutes=61)
    await coordinator.async_tick(now)
    assert coordinator.plan.status == "stale_prices"
    assert not coordinator.plan.slots
    await coordinator.async_arm()
    assert not coordinator.controller.armed
    assert not commands


async def test_future_gas_report_is_rejected_and_never_controls(environment):
    hass, coordinator, commands, _, now = environment
    hass.states.get("sensor.gas").last_reported = now + timedelta(minutes=6)
    with pytest.raises(ValueError, match="in the future"):
        coordinator._local_forecast(now, coordinator.forecast.weather, now)
    await coordinator.async_arm()
    assert not coordinator.controller.armed
    assert not coordinator.plan.slots
    assert not commands


async def test_live_readiness_and_enable_refuse_all_reported_blockers_without_writes(environment):
    hass, coordinator, commands, store, now = environment
    airco = hass.states.get("climate.hp")
    hass.states.async_set(airco.entity_id, "heat", {**airco.attributes, "min_temp": 18})
    nest = hass.states.get("climate.boiler")
    hass.states.async_set(nest.entity_id, "off", nest.attributes)
    hass.states.get("sensor.room").last_reported = now - timedelta(seconds=301)
    await coordinator.async_tick(now)
    assert coordinator.plan.slots  # Advice still works; control is a separate decision.
    report = coordinator.readiness(now)
    assert not report["ready"] and len(report["issues"]) >= 3
    assert HeatingSensor(coordinator, "control_readiness").native_value == "blocked"
    assert not HeatingSensor(coordinator, "plan_hours").extra_state_attributes["control"][
        "readiness"
    ]["ready"]
    await coordinator.async_arm()
    assert not coordinator.controller.armed
    assert commands == []
    store.async_save.assert_not_awaited()


async def test_enable_checks_future_schedule_step_before_claiming_setpoints(environment):
    _, coordinator, commands, store, _ = environment
    from custom_components.smart_house_heating.models import ScheduleWindow

    coordinator.settings = replace(
        coordinator.settings, schedule=(ScheduleWindow((6,), "08:00", "22:00", 21.3),)
    )
    await coordinator.async_arm()
    assert coordinator.controller.reason == "entity_temperature_step"
    assert not coordinator.controller.armed and not commands
    store.async_save.assert_not_awaited()


async def test_republished_old_source_price_cannot_arm_control(environment):
    hass, coordinator, commands, _, now = environment
    state = hass.states.get("sensor.electricity")
    hass.states.async_set(
        state.entity_id,
        state.state,
        {**state.attributes, "fetched_at": (now - timedelta(hours=2)).isoformat()},
    )
    await coordinator.async_tick(now)
    assert coordinator.plan.status == "stale_prices" and not coordinator.plan.slots
    assert not coordinator.readiness(now)["ready"]
    await coordinator.async_arm()
    assert not coordinator.controller.armed and not commands


async def test_explicit_quarter_tariff_never_becomes_an_hourly_runtime_plan(environment):
    hass, coordinator, commands, _, now = environment
    start = now.replace(minute=0, second=0, microsecond=0)
    state = hass.states.get("sensor.electricity")
    hass.states.async_set(
        state.entity_id,
        state.state,
        {
            **state.attributes,
            "valid_from": start.isoformat(),
            "valid_to": (start + timedelta(minutes=15)).isoformat(),
        },
    )
    coordinator.options["electricity_price_attributes"] = ""
    await coordinator.async_tick(now)
    assert not coordinator.plan.slots
    await coordinator.async_arm()
    assert not coordinator.controller.armed and not commands


async def test_far_future_fetch_timestamp_fails_closed_without_dashboard_overflow(environment):
    hass, coordinator, commands, _, now = environment
    state = hass.states.get("sensor.electricity")
    hass.states.async_set(
        state.entity_id,
        state.state,
        {**state.attributes, "fetched_at": "9999-12-31T23:59:59+00:00"},
    )
    await coordinator.async_tick(now)
    sensor = HeatingSensor(coordinator, "plan_hours")
    assert sensor.native_value == 0
    assert not sensor.extra_state_attributes["control"]["readiness"]["ready"]
    assert not sensor.extra_state_attributes["input_validation"]["ok"]
    await coordinator.async_arm()
    assert not commands
