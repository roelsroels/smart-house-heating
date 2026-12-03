"""Reuse HA entity measurements, device labels and hourly weather forecasts."""

import asyncio
from datetime import timedelta

from homeassistant.components.weather.const import WeatherEntityFeature
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er

from .input_validation import data_timestamp, indoor_reading
from .models import WeatherPoint, finite_number
from .providers import _timestamp, _validate_intervals


def hourly_weather_entities(hass):
    return [
        s.entity_id
        for s in hass.states.async_all("weather")
        if isinstance(s.attributes.get("supported_features"), int)
        and s.attributes["supported_features"] & WeatherEntityFeature.FORECAST_HOURLY
    ]


def source_details(hass, entity_id):
    state = hass.states.get(entity_id)
    if state is None:
        return {}
    result = {"name": state.attributes.get("friendly_name", entity_id)}
    registry_entry = er.async_get(hass).async_get(entity_id)
    device = (
        dr.async_get(hass).async_get(registry_entry.device_id)
        if registry_entry and registry_entry.device_id
        else None
    )
    if device and device.model:
        result["model"] = " ".join(part for part in (device.manufacturer, device.model) if part)
    return result


def suggest_room(hass, data):
    """Suggest only an unambiguous mapped measurement; leave existing choices intact."""
    result = dict(data)
    entities = [
        data.get(f"{key}_entity_id")
        for key in ("heat_pump", "boiler")
        if data.get(f"{key}_enabled", True)
    ]
    readable = [
        eid
        for eid in entities
        if eid and indoor_reading(hass, {"indoor_temperature_entity_id": eid})[0] is not None
    ]
    if "indoor_temperature_entity_id" not in result and len(readable) == 1:
        result["indoor_temperature_entity_id"] = readable[0]
    minimum, maximum = 16.0, 24.0
    for eid in entities:
        state = hass.states.get(eid) if eid else None
        if not state or state.attributes.get("temperature_unit") != "°C":
            continue
        try:
            minimum = max(minimum, finite_number(state.attributes.get("min_temp")))
            maximum = min(maximum, finite_number(state.attributes.get("max_temp")))
        except ValueError:
            continue
    if minimum <= maximum:
        result.setdefault("setback_temperature", minimum)
        result.setdefault("target_temperature", max(minimum, min(20.0, maximum)))
    return result


async def fetch_ha_weather(hass, entity_id):
    state = hass.states.get(entity_id)
    if not state or state.state in ("unknown", "unavailable"):
        raise ValueError("Selected HA weather forecast is unavailable")
    if state.attributes.get("temperature_unit") != "°C":
        raise ValueError("Selected HA weather forecast must provide Celsius temperatures")
    async with asyncio.timeout(15):
        response = await hass.services.async_call(
            "weather",
            "get_forecasts",
            {"entity_id": entity_id, "type": "hourly"},
            blocking=True,
            return_response=True,
        )
    rows = (response or {}).get(entity_id, {}).get("forecast", [])
    if not rows:
        raise ValueError("Selected HA weather entity has no hourly forecast")
    points = []
    for row in rows:
        start = _timestamp(row["datetime"])
        points.append(
            WeatherPoint(start, start + timedelta(hours=1), finite_number(row["temperature"]))
        )
    fetched, _ = data_timestamp(state)
    return _validate_intervals(points), fetched
