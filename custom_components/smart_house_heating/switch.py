"""An explicit session-only enable switch; OFF releases owned setpoints."""

from homeassistant.components.switch import SwitchEntity
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN


async def async_setup_entry(hass, entry, async_add_entities):
    async_add_entities([AutomaticControlSwitch(entry.runtime_data)])


class AutomaticControlSwitch(CoordinatorEntity, SwitchEntity):
    _attr_has_entity_name = True
    _attr_name = "Autonomous heating control"
    _attr_icon = "mdi:thermostat-auto"

    def __init__(self, coordinator):
        super().__init__(coordinator)
        self._attr_unique_id = f"{coordinator.entry.entry_id}_automatic_control"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, coordinator.entry.entry_id)}, name=coordinator.options["name"]
        )

    @property
    def is_on(self):
        return self.coordinator.controller.armed

    async def async_turn_on(self, **kwargs):
        await self.coordinator.async_arm(self._context)

    async def async_turn_off(self, **kwargs):
        await self.coordinator.async_pause()
