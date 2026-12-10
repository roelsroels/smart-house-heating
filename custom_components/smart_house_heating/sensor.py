"""Price comparison, forward plan, and visible control status."""

from homeassistant.components.sensor import SensorEntity
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .dashboard import build_dashboard_attributes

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
    "control_readiness": ("Control readiness", None),
    "control_status": ("Control status", None),
    "next_switch": ("Next source change", None),
}


async def async_setup_entry(hass, entry, async_add_entities):
    async_add_entities(HeatingSensor(entry.runtime_data, key) for key in SENSORS)


class HeatingSensor(CoordinatorEntity, SensorEntity):
    """The forward plan is an attribute, keeping the state short and useful."""

    _attr_has_entity_name = True
    _unrecorded_attributes = frozenset(
        {
            "slots",
            "switches",
            "next_switch",
            "advanced_metrics",
            "advisory_slots",
            "advisory_metrics",
            "source_profiles",
            "current_inputs",
            "control",
            "input_validation",
            "issues",
            "warnings",
            "devices",
            "data_timestamps",
        }
    )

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
        if self.key == "control_readiness":
            return "ready" if self.coordinator.readiness()["ready"] else "blocked"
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
            return build_dashboard_attributes(self.coordinator)
        if self.key == "control_readiness":
            return self.coordinator.readiness()
        if self.key == "control_status":
            controller = self.coordinator.controller
            return {
                "armed": controller.armed,
                "recovery_pending": not controller.armed and controller.recovery_pending,
                "last_error": controller.last_error,
                "data_error": self.coordinator.last_error,
            }
        return None
