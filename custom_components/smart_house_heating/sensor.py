"""Price comparison, forward plan, and visible control status."""

from dataclasses import asdict
from datetime import datetime

from homeassistant.components.sensor import SensorEntity
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN

SENSORS = {
    "electricity_price": ("Electricity price", "EUR/kWh"),
    "gas_price": ("Gas price", "EUR/m³"),
    "hp_heat_price": ("Heat pump (Airco) heat price", "EUR/kWh"),
    "gas_heat_price": ("Gas/CV heat price", "EUR/kWh"),
    "cop": ("Estimated COP", None),
    "heat_demand_kw": ("Estimated heat demand", "kW"),
    "outside_temperature": ("Forecast outdoor temperature", "°C"),
    "strategy": ("Recommended source", None),
    "plan_hours": ("Forward plan", "h"),
    "plan_status": ("Plan status", None),
    "control_status": ("Control status", None),
    "next_switch": ("Next source change", None),
}


def serializable(value):
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, dict):
        return {key: serializable(item) for key, item in value.items()}
    if isinstance(value, (tuple, list)):
        return [serializable(item) for item in value]
    return value


async def async_setup_entry(hass, entry, async_add_entities):
    async_add_entities(HeatingSensor(entry.runtime_data, key) for key in SENSORS)


class HeatingSensor(CoordinatorEntity, SensorEntity):
    """The forward plan is an attribute, keeping the state short and useful."""

    _attr_has_entity_name = True
    _unrecorded_attributes = frozenset({"slots", "switches"})

    def __init__(self, coordinator, key):
        super().__init__(coordinator)
        self.key = key
        self._attr_unique_id = f"{coordinator.entry.entry_id}_{key}"
        self._attr_name, self._attr_native_unit_of_measurement = SENSORS[key]
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, coordinator.entry.entry_id)}, name=coordinator.options["name"]
        )

    @property
    def native_value(self):
        plan = self.coordinator.plan
        slots = plan.slots if plan else ()
        if self.key == "plan_hours":
            return len(slots)
        if self.key == "plan_status":
            return plan.status if plan else "missing_data"
        if self.key == "control_status":
            return self.coordinator.controller.reason
        if self.key == "next_switch":
            return next(
                (
                    slot.start.isoformat()
                    for slot in slots[1:]
                    if slot.strategy != slots[0].strategy
                ),
                None,
            )
        if self.key == "strategy" and slots:
            if slots[0].strategy == "hybrid":
                return "Hybrid"
            source = (
                self.coordinator.settings.heat_pump
                if slots[0].strategy == "hp"
                else self.coordinator.settings.boiler
            )
            return source.name if source else None
        return getattr(slots[0], self.key) if slots else None

    @property
    def extra_state_attributes(self):
        if self.key == "plan_hours":
            plan = self.coordinator.plan
            slots = plan.slots if plan else ()
            return {
                "status": plan.status if plan else "missing_data",
                "generated_at": plan.generated_at.isoformat() if plan else None,
                "price_source": self.coordinator.options["price_source"],
                "source_names": {
                    source.kind: source.name for source in self.coordinator.settings.sources
                },
                "slots": [serializable(asdict(slot)) for slot in slots],
                "switches": [
                    {
                        "at": current.start.isoformat(),
                        "from": prior.strategy,
                        "to": current.strategy,
                    }
                    for prior, current in zip(slots, slots[1:], strict=False)
                    if current.strategy != prior.strategy
                ],
            }
        if self.key == "control_status":
            controller = self.coordinator.controller
            return {
                "armed": controller.armed,
                "recovery_pending": controller.recovery_pending,
                "last_error": controller.last_error,
                "data_error": self.coordinator.last_error,
            }
        return None
