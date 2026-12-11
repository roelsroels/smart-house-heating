"""Smart house heating custom integration."""

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryError

from .const import DOMAIN, PLATFORMS


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up advisory entities and a disarmed controller."""
    from .config_flow import validate_config
    from .coordinator import HeatingCoordinator
    from .frontend_registration import async_register_frontend
    from .timezones import DEFAULT_TIME_ZONE, async_load_time_zones

    try:
        data = {**entry.data, **entry.options}
        time_zones = await async_load_time_zones(data.get("timezone", DEFAULT_TIME_ZONE))
        options = validate_config(data)
        mapped = {options.get(key) for key in ("heat_pump_entity_id", "boiler_entity_id")} - {
            None,
            "",
        }
        for other in hass.config_entries.async_entries(DOMAIN):
            if other.entry_id == entry.entry_id:
                continue
            data = {**other.data, **other.options}
            if mapped & {data.get("heat_pump_entity_id"), data.get("boiler_entity_id")}:
                raise ValueError(
                    "A climate entity is already mapped to another Smart house heating zone"
                )
    except (ValueError, TypeError, KeyError) as err:
        raise ConfigEntryError(str(err)) from err
    await async_register_frontend(hass)
    coordinator = HeatingCoordinator(hass, entry, options, time_zones=time_zones)
    entry.runtime_data = coordinator
    await coordinator.async_initialize()
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    coordinator.async_start()
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Release owned setpoints, then remove the advisory entities."""
    coordinator = entry.runtime_data
    await coordinator.async_close()
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
