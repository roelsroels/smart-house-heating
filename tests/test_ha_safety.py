"""Check Home Assistant's state/context boundary without heating devices."""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from homeassistant.core import Context, State

from custom_components.smart_house_heating.coordinator import (
    HAClimateAdapter,
    HeatingCoordinator,
    finite,
)
from custom_components.smart_house_heating.models import Source


def adapter_with_state(**attributes):
    values = {
        "temperature": 20,
        "temperature_unit": "°C",
        "supported_features": 1,
        "min_temp": 7,
        "max_temp": 30,
        "target_temp_step": 0.5,
    }
    values.update(attributes)
    states = {"climate.hp": State("climate.hp", "heat", values)}
    hass = SimpleNamespace(
        states=SimpleNamespace(get=states.get),
        services=SimpleNamespace(async_call=AsyncMock()),
    )
    return HAClimateAdapter(hass, AsyncMock()), states


@pytest.mark.parametrize("features", [None, "unavailable", True, False, 1.5, float("nan"), 10**400])
def test_invalid_features_are_unavailable_not_exceptions(features):
    async def scenario():
        adapter, _ = adapter_with_state(supported_features=features)
        snapshot = await adapter.read("climate.hp")
        assert not snapshot.available
        with pytest.raises(ValueError):
            await adapter.write("climate.hp", 21)
        adapter.hass.services.async_call.assert_not_called()

    asyncio.run(scenario())


@pytest.mark.parametrize(
    "attributes,target",
    [
        ({"temperature_unit": "°F"}, 21),
        ({"temperature_unit": None}, 21),
        ({"supported_features": 0}, 21),
        ({"target_temp_step": 0.5}, 21.3),
        ({"target_temp_step": 0}, 21),
        ({"target_temp_step": None}, 21),
        ({}, 100),
    ],
)
def test_adapter_rechecks_units_limits_features_and_target_step(attributes, target):
    async def scenario():
        adapter, _ = adapter_with_state(**attributes)
        with pytest.raises(ValueError):
            await adapter.write("climate.hp", target)
        adapter.hass.services.async_call.assert_not_called()

    asyncio.run(scenario())


def test_adapter_only_sets_temperature_and_preserves_user_permissions():
    async def scenario():
        adapter, _ = adapter_with_state()
        adapter.context = Context(user_id="example-user")
        await adapter.write("climate.hp", 21)
        args, kwargs = adapter.hass.services.async_call.call_args
        assert args == (
            "climate",
            "set_temperature",
            {"entity_id": "climate.hp", "temperature": 21},
        )
        assert kwargs["blocking"] is True
        assert kwargs["context"].user_id == "example-user"
        assert kwargs["context"].parent_id == adapter.context.id

    asyncio.run(scenario())


def event_coordinator(adapter):
    coordinator = object.__new__(HeatingCoordinator)
    coordinator._closing = False
    coordinator.settings = SimpleNamespace(
        heat_pump=Source("hp", "Heat pump", "climate.hp"), boiler=None
    )
    coordinator.adapter = adapter
    coordinator.controller = AsyncMock()
    coordinator.async_tick = AsyncMock()
    return coordinator


def test_manual_event_uses_its_snapshot_even_if_live_state_has_changed_again():
    async def scenario():
        adapter, states = adapter_with_state()
        coordinator = event_coordinator(adapter)
        manual_state = State(
            "climate.hp", "heat", {**states["climate.hp"].attributes, "temperature": 22}
        )
        states["climate.hp"] = State(
            "climate.hp", "heat", {**states["climate.hp"].attributes, "temperature": 21}
        )
        await coordinator.async_state_changed(
            SimpleNamespace(data={"entity_id": "climate.hp", "new_state": manual_state})
        )
        snapshot = coordinator.controller.async_external_change.call_args.args[0]
        assert snapshot.target_temperature == 22
        coordinator.async_tick.assert_awaited_once()

    asyncio.run(scenario())


def test_removed_thermostat_event_triggers_unavailable_snapshot_immediately():
    async def scenario():
        adapter, _ = adapter_with_state()
        coordinator = event_coordinator(adapter)
        await coordinator.async_state_changed(
            SimpleNamespace(data={"entity_id": "climate.hp", "new_state": None})
        )
        snapshot = coordinator.controller.async_external_change.call_args.args[0]
        assert snapshot.entity_id == "climate.hp" and not snapshot.available

    asyncio.run(scenario())


def test_unloading_rejects_late_arm_and_refresh():
    async def scenario():
        adapter, _ = adapter_with_state()
        coordinator = event_coordinator(adapter)
        coordinator._closing = True
        coordinator.plan = "existing plan"
        await coordinator.async_arm(Context())
        assert await coordinator._async_update_data() == "existing plan"
        coordinator.controller.async_arm.assert_not_called()

    asyncio.run(scenario())


def test_tick_queued_before_unload_rechecks_closing_after_lock():
    async def scenario():
        coordinator = object.__new__(HeatingCoordinator)
        coordinator._closing = False
        coordinator._tick_lock = asyncio.Lock()
        coordinator._rebuild = AsyncMock()
        await coordinator._tick_lock.acquire()
        tick = asyncio.create_task(coordinator.async_tick())
        await asyncio.sleep(0)
        coordinator._closing = True
        coordinator._tick_lock.release()
        await tick
        coordinator._rebuild.assert_not_called()

    asyncio.run(scenario())


def test_finite_overflow_is_missing():
    assert finite(10**400) is None
