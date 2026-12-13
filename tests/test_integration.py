"""Exercise the HA adapter with real HA states/services, without any devices."""

import asyncio
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from homeassistant.components.climate import ClimateEntityFeature
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EVENT_HOMEASSISTANT_STARTED
from homeassistant.core import Context, HomeAssistant

from custom_components.smart_house_heating.config_flow import validate_config
from custom_components.smart_house_heating.coordinator import HeatingCoordinator
from custom_components.smart_house_heating.models import Forecast, WeatherPoint
from custom_components.smart_house_heating.sensor import HeatingSensor
from custom_components.smart_house_heating.switch import AutomaticControlSwitch
from custom_components.smart_house_heating.timezones import async_load_time_zones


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
                "hvac_modes": ["heat", "off"],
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
            call.data.get("hvac_mode", state.state),
            {**state.attributes, "temperature": call.data["temperature"]},
            context=call.context,
        )

    async def set_hvac_mode(call):
        commands.append(call)
        state = hass.states.get(call.data["entity_id"])
        hass.states.async_set(
            state.entity_id, call.data["hvac_mode"], dict(state.attributes), context=call.context
        )

    hass.services.async_register("climate", "set_temperature", set_temperature)
    hass.services.async_register("climate", "set_hvac_mode", set_hvac_mode)
    options = validate_config(
        {
            "name": "Test zone",
            "control_mode": "autonomous",
            "autonomous_confirmed": True,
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
        patch(
            "custom_components.smart_house_heating.coordinator.Store",
            side_effect=lambda *args: (
                MagicMock(async_load=AsyncMock(return_value=None), async_save=AsyncMock())
                if str(args[-1]).endswith(".history")
                else store
            ),
        ),
        patch(
            "custom_components.smart_house_heating.coordinator.async_get_clientsession",
            return_value=MagicMock(),
        ),
        patch(
            "custom_components.smart_house_heating.coordinator.fetch_weather",
            AsyncMock(return_value=weather),
        ),
    ):
        coordinator = HeatingCoordinator(
            hass, entry, options, time_zones=await async_load_time_zones(options["timezone"])
        )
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


async def test_arm_switches_sources_then_restores(environment):
    hass, coordinator, commands, store, _ = environment
    await coordinator.async_arm(Context(user_id="example-user"))
    assert coordinator.controller.armed
    assert [(c.service, dict(c.data)) for c in commands] == [
        ("set_hvac_mode", {"entity_id": "climate.boiler", "hvac_mode": "off"}),
        ("set_temperature", {"entity_id": "climate.hp", "hvac_mode": "heat", "temperature": 20}),
    ]
    assert all(call.context.user_id == "example-user" for call in commands)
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


async def test_cached_published_gas_is_valid_until_its_actual_expiry(environment):
    hass, coordinator, commands, _, now = environment
    gas = hass.states.get("sensor.gas")
    end = now.replace(minute=0, second=0, microsecond=0) + timedelta(hours=12)
    fetched = now - timedelta(hours=40)
    hass.states.async_set(
        gas.entity_id,
        gas.state,
        {
            **gas.attributes,
            "fetched_at": fetched.isoformat(),
            "valid_from": (end - timedelta(days=1)).isoformat(),
            "valid_until": end.isoformat(),
        },
    )
    await coordinator.async_tick(now)
    assert coordinator.plan.slots[0].gas_price == pytest.approx(1.20)
    assert not coordinator.plan.slots[0].gas_estimated
    assert coordinator.forecast.gas[0].start == end - timedelta(days=1)
    assert coordinator.forecast.gas[0].end == end
    assert len(coordinator.plan.slots) == 12
    assert coordinator.plan.status == "limited_missing_gas"
    assert hass.states.get(gas.entity_id).attributes["fetched_at"] == fetched.isoformat()
    assert not commands
    with pytest.raises(ValueError, match="published validity"):
        coordinator._local_gas(end, coordinator.options)


async def test_published_next_gas_day_restores_full_plan_at_correct_all_in_price(environment):
    hass, coordinator, commands, _, now = environment
    gas = hass.states.get("sensor.gas")
    boundary = now.replace(minute=0, second=0, microsecond=0) + timedelta(hours=12)
    fetched = now - timedelta(hours=40)
    current = {
        "start": (boundary - timedelta(days=1)).isoformat(),
        "end": boundary.isoformat(),
        "price": 1.20,
        "fetched_at": fetched.isoformat(),
    }
    tomorrow = {
        "start": boundary.isoformat(),
        "end": (boundary + timedelta(days=1)).isoformat(),
        "price": 1.35,
        "fetched_at": (now - timedelta(hours=2)).isoformat(),
    }
    attrs = {
        **gas.attributes,
        "fetched_at": fetched.isoformat(),
        "valid_from": current["start"],
        "valid_until": current["end"],
        "all_in_prices": [current, tomorrow],
    }
    hass.states.async_set(gas.entity_id, gas.state, attrs)
    await coordinator.async_tick(now)
    assert coordinator.plan.status == "ready"
    assert len(coordinator.plan.slots) == 24
    assert all(slot.gas_price == pytest.approx(1.20) for slot in coordinator.plan.slots[:12])
    assert all(slot.gas_price == pytest.approx(1.35) for slot in coordinator.plan.slots[12:])
    assert not any(slot.gas_estimated for slot in coordinator.plan.slots)
    assert not commands
    # A missing next day must shorten the plan, never fill with today's tariff.
    attrs["all_in_prices"] = [current]
    hass.states.async_set(gas.entity_id, gas.state, attrs)
    await coordinator.async_tick(now)
    assert len(coordinator.plan.slots) == 12
    assert coordinator.plan.status == "limited_missing_gas"
    # A real gap before tomorrow's record is also never bridged.
    attrs["all_in_prices"] = [
        current,
        {**tomorrow, "start": (boundary + timedelta(hours=1)).isoformat()},
    ]
    hass.states.async_set(gas.entity_id, gas.state, attrs)
    await coordinator.async_tick(now)
    assert len(coordinator.plan.slots) == 12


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
        coordinator._local_gas(now, coordinator.options)
    partial = coordinator._local_forecast(now, coordinator.forecast.weather, now)
    assert partial.electricity and not partial.gas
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
    hass.states.get("sensor.room").last_reported = now - timedelta(seconds=1801)
    await coordinator.async_tick(now)
    assert coordinator.plan.slots  # Advice still works; control is a separate decision.
    report = coordinator.readiness(now)
    assert not report["ready"] and len(report["issues"]) >= 2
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


async def test_boot_with_late_prices_keeps_weather_and_recovers_without_reload(environment):
    hass, coordinator, commands, store, now = environment
    weather = coordinator.forecast.weather
    price = hass.states.get("sensor.electricity")
    coordinator.forecast = Forecast(
        (), (), (), datetime.min.replace(tzinfo=UTC), datetime.min.replace(tzinfo=UTC)
    )
    hass.states.async_set(price.entity_id, "unavailable")
    await coordinator.async_refresh()
    assert not coordinator.plan.slots
    assert coordinator.forecast.weather == weather
    # The source appears later during startup; no manual integration reload.
    hass.states.async_set(price.entity_id, price.state, price.attributes)
    await coordinator.async_state_changed(SimpleNamespace(data={"entity_id": price.entity_id}))
    assert len(coordinator.plan.slots) == 24
    assert HeatingSensor(coordinator, "electricity_price").native_value == pytest.approx(0.2)
    assert HeatingSensor(coordinator, "cop").native_value is not None
    assert coordinator.last_error is None
    assert not coordinator.controller.armed and not commands
    store.async_save.assert_not_awaited()


def empty_forecast():
    return Forecast((), (), (), datetime.min.replace(tzinfo=UTC), datetime.min.replace(tzinfo=UTC))


async def test_started_event_catches_prices_that_arrived_before_subscriptions(environment):
    hass, coordinator, commands, store, _ = environment
    weather = coordinator.forecast.weather
    price = hass.states.get("sensor.electricity")
    coordinator.forecast = empty_forecast()
    hass.states.async_set(price.entity_id, "unavailable")
    with patch(
        "custom_components.smart_house_heating.coordinator.fetch_weather",
        AsyncMock(return_value=weather),
    ) as fetch:
        await coordinator.async_refresh()
        hass.states.async_set(price.entity_id, price.state, price.attributes)
        assert not coordinator.plan.slots
        updates = []
        unsubscribe = coordinator.async_add_listener(
            lambda: updates.append(HeatingSensor(coordinator, "plan_hours").native_value)
        )
        try:
            coordinator.async_start()
            hass.bus.async_fire(EVENT_HOMEASSISTANT_STARTED)
            await hass.async_block_till_done()
            assert updates[-1] == 24
            assert (
                len(HeatingSensor(coordinator, "plan_hours").extra_state_attributes["slots"]) == 24
            )
            fetch.assert_awaited_once()
            assert coordinator.update_interval == timedelta(minutes=15)
        finally:
            unsubscribe()
    assert not coordinator.controller.armed and commands == []
    store.async_save.assert_not_awaited()


async def test_price_entity_event_after_boot_publishes_advice_without_cloud_refetch(environment):
    hass, coordinator, commands, _, _ = environment
    weather = coordinator.forecast.weather
    price = hass.states.get("sensor.electricity")
    coordinator.forecast = empty_forecast()
    hass.states.async_set(price.entity_id, "unknown")
    with patch(
        "custom_components.smart_house_heating.coordinator.fetch_weather",
        AsyncMock(return_value=weather),
    ) as fetch:
        await coordinator.async_refresh()
        coordinator.async_start()
        hass.bus.async_fire(EVENT_HOMEASSISTANT_STARTED)
        await hass.async_block_till_done()
        assert not coordinator.plan.slots
        hass.states.async_set(price.entity_id, price.state, price.attributes)
        await hass.async_block_till_done()
        assert len(coordinator.plan.slots) == 24
        assert coordinator.last_error is None
        fetch.assert_awaited_once()
    assert not coordinator.controller.armed and not commands


async def test_boot_network_failure_retries_after_started_and_updates_entities(environment):
    hass, coordinator, commands, store, _ = environment
    weather = coordinator.forecast.weather
    coordinator.forecast = empty_forecast()
    with patch(
        "custom_components.smart_house_heating.coordinator.fetch_weather",
        AsyncMock(side_effect=[OSError("network not ready"), weather]),
    ) as fetch:
        await coordinator.async_refresh()
        assert not coordinator.plan.slots
        assert coordinator.update_interval == timedelta(seconds=30)
        coordinator.async_start()
        hass.bus.async_fire(EVENT_HOMEASSISTANT_STARTED)
        await hass.async_block_till_done()
        assert fetch.await_count == 2
        assert len(coordinator.plan.slots) == 24
        assert coordinator.last_error is None
        assert coordinator.update_interval == timedelta(minutes=15)
    assert not coordinator.controller.armed and not commands
    store.async_save.assert_not_awaited()


async def test_provider_retry_backoff_is_bounded_and_resets_after_recovery(environment):
    _, coordinator, commands, _, _ = environment
    weather = coordinator.forecast.weather
    coordinator.forecast = empty_forecast()
    with patch(
        "custom_components.smart_house_heating.coordinator.fetch_weather",
        AsyncMock(side_effect=OSError("offline")),
    ):
        for seconds in (30, 60, 120, 240, 300, 300):
            await coordinator.async_refresh()
            assert coordinator.update_interval == timedelta(seconds=seconds)
            assert not coordinator.plan.slots
    with patch(
        "custom_components.smart_house_heating.coordinator.fetch_weather",
        AsyncMock(return_value=weather),
    ):
        await coordinator.async_refresh()
    assert len(coordinator.plan.slots) == 24
    assert coordinator.update_interval == timedelta(minutes=15)
    assert not coordinator.controller.armed and not commands


async def test_price_recovery_does_not_hide_unresolved_provider_failure(environment):
    hass, coordinator, _, _, _ = environment
    price = hass.states.get("sensor.electricity")
    coordinator.forecast = empty_forecast()
    hass.states.async_set(price.entity_id, "unavailable")
    with patch(
        "custom_components.smart_house_heating.coordinator.fetch_weather",
        AsyncMock(side_effect=OSError("offline")),
    ):
        await coordinator.async_refresh()
    assert coordinator.last_error == "invalid_local_prices"
    hass.states.async_set(price.entity_id, price.state, price.attributes)
    await coordinator.async_tick()
    assert coordinator.last_error == "OSError"
    assert not coordinator.plan.slots


async def test_unloaded_startup_subscription_does_not_fetch_or_publish(environment):
    hass, coordinator, commands, _, _ = environment
    coordinator.async_start()
    await coordinator.async_close()
    with (
        patch.object(coordinator, "async_tick", AsyncMock()) as tick,
        patch.object(coordinator, "async_request_refresh", AsyncMock()) as refresh,
    ):
        hass.bus.async_fire(EVENT_HOMEASSISTANT_STARTED)
        await hass.async_block_till_done()
        tick.assert_not_awaited()
        refresh.assert_not_awaited()
    assert not commands


async def test_weather_fetch_finishing_after_unload_does_not_repopulate_data(environment):
    _, coordinator, commands, _, _ = environment
    weather = coordinator.forecast.weather
    coordinator.forecast = empty_forecast()
    entered, finish = asyncio.Event(), asyncio.Event()

    async def delayed(*_):
        entered.set()
        await finish.wait()
        return weather

    with patch("custom_components.smart_house_heating.coordinator.fetch_weather", delayed):
        task = asyncio.create_task(coordinator.async_refresh())
        await entered.wait()
        await coordinator.async_close()
        finish.set()
        await task
    assert not coordinator.forecast.weather
    assert not commands


async def test_empty_weather_response_retries_without_renewing_cached_timestamp(environment):
    _, coordinator, _, _, _ = environment
    cached = coordinator.forecast
    with patch(
        "custom_components.smart_house_heating.coordinator.fetch_weather",
        AsyncMock(return_value=()),
    ):
        await coordinator.async_refresh()
    assert coordinator.forecast.weather == cached.weather
    assert coordinator.forecast.weather_fetched_at == cached.weather_fetched_at
    assert coordinator.update_interval == timedelta(seconds=30)


async def test_direct_provider_also_recovers_after_startup_without_rearming(environment):
    hass, coordinator, commands, _, _ = environment
    valid = coordinator.forecast
    coordinator.forecast = empty_forecast()
    coordinator.options["price_source"] = "energyzero"
    with patch(
        "custom_components.smart_house_heating.coordinator.async_fetch_forecast",
        AsyncMock(side_effect=[OSError("network not ready"), valid]),
    ) as fetch:
        await coordinator.async_refresh()
        assert coordinator.update_interval == timedelta(seconds=30)
        coordinator.async_start()
        hass.bus.async_fire(EVENT_HOMEASSISTANT_STARTED)
        await hass.async_block_till_done()
        assert fetch.await_count == 2
        assert len(coordinator.plan.slots) == 24
        assert coordinator.update_interval == timedelta(minutes=15)
    assert not coordinator.controller.armed and not commands


async def test_minute_supervision_does_not_postpone_provider_poll_or_retry(environment):
    _, coordinator, _, _, _ = environment
    unsubscribe = coordinator.async_add_listener(lambda: None)
    try:
        for seconds in (900, 30, 120):
            coordinator.update_interval = timedelta(seconds=seconds)
            coordinator._schedule_refresh()
            pending = coordinator._unsub_refresh.__self__
            deadline = pending.when()
            before = coordinator.hass.loop.time()
            # Simulate later sensor reports without sleeping or making requests.
            for elapsed in (5, 10, 15):
                with patch.object(coordinator.hass.loop, "time", return_value=before + elapsed):
                    await coordinator.async_tick()
                assert not pending.cancelled()
                assert coordinator._unsub_refresh.__self__.when() == deadline
    finally:
        unsubscribe()


async def test_autonomous_starts_from_off_and_manual_off_pauses(environment):
    hass, coordinator, commands, _, _ = environment
    for entity_id in ("climate.hp", "climate.boiler"):
        state = hass.states.get(entity_id)
        hass.states.async_set(entity_id, "off", {**state.attributes, "temperature": None})
    coordinator.async_start()
    with patch(
        "custom_components.smart_house_heating.coordinator.persistent_notification.async_create"
    ) as notice:
        await coordinator.async_arm(Context(user_id="operator"))
        await hass.async_block_till_done()
        assert coordinator.controller.armed
        assert hass.states.get("climate.hp").state == "heat"
        assert hass.states.get("climate.hp").attributes["temperature"] == 20
        assert hass.states.get("climate.boiler").state == "off"
        notice.assert_called_once()
    # Room readings can retain a user context; they are not a manual control change.
    state = hass.states.get("climate.hp")
    hass.states.async_set(
        state.entity_id,
        state.state,
        {**state.attributes, "current_temperature": 19.7},
        context=Context(user_id="operator"),
    )
    await hass.async_block_till_done()
    assert coordinator.controller.armed
    state = hass.states.get("climate.hp")
    hass.states.async_set(
        state.entity_id,
        "off",
        {**state.attributes, "temperature": None},
        context=Context(user_id="operator"),
    )
    await hass.async_block_till_done()
    assert not coordinator.controller.armed
    assert coordinator.controller.reason == "manual_override"
    assert hass.states.get("climate.hp").state == "off"
    assert not any(c.data.get("entity_id") == "climate.boiler" for c in commands)


async def test_autonomous_cannot_be_enabled_without_configuration_acknowledgement(environment):
    from homeassistant.exceptions import HomeAssistantError

    _, coordinator, commands, _, _ = environment
    coordinator.options["autonomous_confirmed"] = False
    with pytest.raises(HomeAssistantError, match="acknowledge"):
        await coordinator.async_arm()
    assert not coordinator.controller.armed and not commands


async def test_automatic_price_units_and_climate_temperature_work_in_runtime(environment):
    hass, coordinator, commands, _, _ = environment
    state = hass.states.get("sensor.electricity")
    attrs = dict(state.attributes)
    attrs["prices"] = [{**r, "price": r["price"] * 1000} for r in attrs["prices"]]
    attrs["unit_of_measurement"] = "EUR/MWh"
    hass.states.async_set(state.entity_id, "200", attrs)
    climate = hass.states.get("climate.hp")
    hass.states.async_set(
        climate.entity_id, "off", {**climate.attributes, "current_temperature": 19.3}
    )
    coordinator.options.update(price_format="automatic", indoor_temperature_entity_id="climate.hp")
    await coordinator.async_tick()
    assert coordinator.plan.slots[0].electricity_price == pytest.approx(0.2)
    assert coordinator.indoor()[0] == 19.3
    assert coordinator.readiness()["ready"]
    assert not commands


async def test_existing_hourly_weather_is_read_only_and_keeps_source_age(environment):
    from homeassistant.core import SupportsResponse

    hass, coordinator, commands, _, now = environment
    fetched = now - timedelta(hours=2)
    hass.states.async_set(
        "weather.home", "cloudy", {"temperature_unit": "°C", "fetched_at": fetched.isoformat()}
    )
    start = now.replace(minute=0, second=0, microsecond=0)

    async def forecasts(call):
        assert call.data["type"] == "hourly"
        return {
            "weather.home": {
                "forecast": [
                    {"datetime": (start + timedelta(hours=i)).isoformat(), "temperature": 7}
                    for i in range(24)
                ]
            }
        }

    hass.services.async_register(
        "weather", "get_forecasts", forecasts, supports_response=SupportsResponse.ONLY
    )
    coordinator.options["weather_entity_id"] = "weather.home"
    with patch(
        "custom_components.smart_house_heating.coordinator.fetch_weather",
        AsyncMock(side_effect=AssertionError("No duplicate weather fetch")),
    ):
        await coordinator.async_refresh()
    assert coordinator.forecast.weather_fetched_at == fetched
    assert not coordinator.plan.slots and coordinator.plan.status == "stale_weather"
    assert not commands


async def test_temperature_timeout_stops_all_without_restarting_previous_cv(environment):
    hass, coordinator, commands, _, now = environment
    await coordinator.async_arm()
    assert coordinator.controller.armed
    hass.states.get("sensor.room").last_reported = now - timedelta(minutes=31)
    await coordinator.async_tick(now)
    assert not coordinator.controller.armed
    assert coordinator.controller.reason == "temperature_timeout_off"
    assert all(hass.states.get(eid).state == "off" for eid in ("climate.hp", "climate.boiler"))
    assert coordinator.plan.slots  # Old room reading affects control, not advisory visibility.
    attrs = HeatingSensor(coordinator, "plan_hours").extra_state_attributes
    assert attrs["slots"] and attrs["current_inputs"]["inside_origin"] == "estimated"
    await coordinator.async_pause()
    await coordinator.async_tick(now + timedelta(seconds=30))
    assert all(hass.states.get(eid).state == "off" for eid in ("climate.hp", "climate.boiler"))


async def test_timeout_cheapest_fallback_stays_armed_and_other_limits_still_apply(environment):
    hass, coordinator, _, _, now = environment
    coordinator.options["temperature_timeout_action"] = "keep_cheapest"
    await coordinator.async_arm()
    state = hass.states.get("sensor.electricity")
    hass.states.async_set(
        state.entity_id,
        "1.2",
        {
            **state.attributes,
            "prices": [{**row, "price": 1.2} for row in state.attributes["prices"]],
        },
    )
    hass.states.get("sensor.room").last_reported = now - timedelta(minutes=31)
    await coordinator.async_tick(now)
    assert (
        coordinator.plan.slots[0].strategy == "gas"
    )  # New economics don't replace the saved fallback source.
    assert coordinator.controller.armed and coordinator.controller.reason == "temperature_fallback"
    assert (
        hass.states.get("climate.hp").state == "heat"
        and hass.states.get("climate.boiler").state == "off"
    )
    assert coordinator.readiness(now)["ready"]
    attrs = HeatingSensor(coordinator, "plan_hours").extra_state_attributes
    assert not attrs["control"]["recovery_pending"]
    await coordinator.async_tick(now + timedelta(hours=2))  # Other stale inputs still stop control.
    assert (
        not coordinator.controller.armed
        and coordinator.controller.reason == "temperature_fallback_blocked"
    )
    assert all(hass.states.get(eid).state == "off" for eid in ("climate.hp", "climate.boiler"))


async def test_missing_prices_keep_last_advice_and_history_cannot_enable_control(environment):
    hass, coordinator, commands, _, now = environment
    state = hass.states.get("sensor.gas")
    hass.states.async_set(state.entity_id, "unavailable", state.attributes)
    await coordinator.async_tick(now)
    assert not coordinator.plan.slots
    attrs = HeatingSensor(coordinator, "plan_hours").extra_state_attributes
    assert attrs["advisory_slots"] and attrs["advisory_metrics"]
    assert not attrs["control"]["readiness"]["ready"]
    assert any("Gas" in issue for issue in attrs["input_validation"]["issues"])
    await coordinator.async_arm()
    assert not coordinator.controller.armed and not commands


async def test_configuration_heating_test_uses_submitted_entities_and_restores(environment):
    hass, coordinator, commands, _, _ = environment
    report = await coordinator.async_test_controls(coordinator.options)
    assert sum("acknowledged" in line for line in report) == 8
    assert not coordinator.controller.armed and not coordinator.controller.recovery_pending
    assert hass.states.get("climate.hp").state == "heat"
    assert hass.states.get("climate.hp").attributes["temperature"] == 19
    assert hass.states.get("climate.boiler").attributes["temperature"] == 18
    assert {command.service for command in commands} == {"set_temperature", "set_hvac_mode"}
    commands.clear()
    data = {**coordinator.options, "heat_pump_entity_id": "climate.missing"}
    report = await coordinator.async_test_controls(data)
    assert any("climate.missing" in line and "unavailable" in line for line in report)
    assert not commands
