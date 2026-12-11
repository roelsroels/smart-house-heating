"""Explicit all-in price parsing and bounded requests to public providers."""

from __future__ import annotations

import asyncio
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime, timedelta
from typing import Any

from aiohttp import ClientError, ClientSession, ClientTimeout
from homeassistant.util import dt as dt_util

from .models import Forecast, PricePoint, Settings, WeatherPoint, finite_number

ENERGYZERO_URL = "https://public.api.energyzero.nl/public/v1/prices"
WEATHER_URL = "https://api.open-meteo.com/v1/forecast"


class ProviderError(ValueError):
    """The provider did not return usable, unambiguous data."""


def _timestamp(value: Any) -> datetime:
    if isinstance(value, datetime):
        result = value
    elif isinstance(value, (int, float)) and not isinstance(value, bool):
        try:
            result = datetime.fromtimestamp(finite_number(value), UTC)
        except (OverflowError, OSError, ValueError) as err:
            raise ProviderError("invalid timestamp") from err
    elif isinstance(value, str):
        try:
            result = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError as err:
            raise ProviderError("invalid timestamp") from err
    else:
        raise ProviderError("invalid timestamp")
    if result.utcoffset() is None:
        raise ProviderError("timestamps must include a UTC offset")
    return result.astimezone(UTC)


def _validate_intervals(points: Sequence[PricePoint] | Sequence[WeatherPoint]) -> tuple:
    ordered = tuple(sorted(points, key=lambda p: p.start))
    if any(left.end > right.start for left, right in zip(ordered, ordered[1:], strict=False)):
        raise ProviderError("duplicate or overlapping forecast intervals")
    return ordered


def parse_energyzero(payload: Mapping[str, Any]) -> tuple[PricePoint, ...]:
    """Use only the documented all-in VAT-inclusive series, never base prices."""
    entries = payload.get("all_in_with_vat", payload.get("allInWithVat"))
    if not isinstance(entries, list) or not entries:
        raise ProviderError("missing all-in VAT-inclusive prices")
    points = []
    try:
        for item in entries:
            if not isinstance(item, Mapping):
                raise ProviderError("price entry must be an object")
            price = item["price"]
            value = price["value"] if isinstance(price, Mapping) else price
            points.append(
                PricePoint(_timestamp(item["start"]), _timestamp(item["end"]), finite_number(value))
            )
    except (KeyError, TypeError, ValueError) as err:
        raise ProviderError("invalid all-in price entry") from err
    return _validate_intervals(points)


def parse_entity_electricity(
    attributes: Mapping[str, Any],
    attribute_names: Sequence[str] | str,
    *,
    start_key: str = "start",
    end_key: str = "end",
    value_key: str = "price",
    interval_minutes: float = 60,
    factor: float = 1,
) -> tuple[PricePoint, ...]:
    """Parse an explicitly mapped HA forecast, without guessing taxes or units.

    The user confirms all-in prices and selects a factor to convert to EUR/kWh.
    Missing end times use the user's declared interval, never the next record.
    No configured attributes returns no forecast; current-state fallback is
    deliberately owned by the HA adapter and is limited to the current hour.
    """
    try:
        interval = finite_number(interval_minutes, "interval_minutes")
        conversion = finite_number(factor, "factor")
    except ValueError as err:
        raise ProviderError(str(err)) from err
    if not 1 <= interval <= 1440 or not 0 < conversion <= 1000:
        raise ProviderError("invalid price interval or unit conversion")
    if isinstance(attribute_names, str):
        attribute_names = [name.strip() for name in attribute_names.split(",") if name.strip()]
    points = []
    try:
        for name in attribute_names:
            entries = attributes.get(name)
            # Tomorrow may be absent until the provider publishes it.
            if entries is None:
                continue
            if not isinstance(entries, (list, tuple)):
                raise ProviderError(f"forecast attribute {name} must be a list")
            for entry in entries:
                if not isinstance(entry, Mapping):
                    raise ProviderError("forecast entry must be an object")
                start = _timestamp(entry[start_key])
                end = (
                    _timestamp(entry[end_key])
                    if end_key and end_key in entry
                    else start + timedelta(minutes=interval)
                )
                value = entry[value_key]
                if isinstance(value, Mapping):
                    value = value["value"]
                points.append(PricePoint(start, end, finite_number(value) * conversion))
    except (KeyError, TypeError, ValueError) as err:
        raise ProviderError("invalid configured electricity forecast") from err
    return _validate_intervals(points)


def parse_weather(payload: Mapping[str, Any]) -> tuple[WeatherPoint, ...]:
    """Parse Open-Meteo's UTC Unix timestamps to avoid ambiguous DST hours."""
    try:
        hourly = payload["hourly"]
        times, temperatures = hourly["time"], hourly["temperature_2m"]
        if (
            not isinstance(times, list)
            or not isinstance(temperatures, list)
            or len(times) != len(temperatures)
            or not times
        ):
            raise ProviderError("weather times and temperatures do not match")
        if payload.get("hourly_units", {}).get("temperature_2m", "°C") != "°C":
            raise ProviderError("forecast temperature must be Celsius")
        points = []
        for timestamp, value in zip(times, temperatures, strict=True):
            if not isinstance(timestamp, (int, float)) or isinstance(timestamp, bool):
                raise ProviderError("weather timestamps must be Unix timestamps")
            start = _timestamp(timestamp)
            points.append(WeatherPoint(start, start + timedelta(hours=1), finite_number(value)))
    except (KeyError, TypeError, ValueError) as err:
        raise ProviderError("invalid weather forecast") from err
    return _validate_intervals(points)


async def _get_json(
    session: ClientSession, url: str, params: Mapping[str, str]
) -> Mapping[str, Any]:
    try:
        async with session.get(
            url,
            params=params,
            timeout=ClientTimeout(total=20),
            headers={"Accept": "application/json"},
        ) as response:
            response.raise_for_status()
            payload = await response.json()
    except (ClientError, TimeoutError, ValueError) as err:
        raise ProviderError("public provider request failed") from err
    if not isinstance(payload, Mapping):
        raise ProviderError("provider response must be an object")
    return payload


async def fetch_weather(
    session: ClientSession, settings: Settings, now: datetime
) -> tuple[WeatherPoint, ...]:
    """Fetch only weather for users who already have price entities in HA."""
    payload = await _get_json(
        session,
        WEATHER_URL,
        {
            "latitude": str(settings.latitude),
            "longitude": str(settings.longitude),
            "hourly": "temperature_2m",
            "forecast_days": "3",
            "timezone": "GMT",
            "timeformat": "unixtime",
            "temperature_unit": "celsius",
        },
    )
    return parse_weather(payload)


async def fetch_energyzero(
    session: ClientSession, settings: Settings, now: datetime
) -> tuple[tuple[PricePoint, ...], tuple[PricePoint, ...]]:
    """Fetch all published days around today, including tomorrow when present."""
    time_zone = await dt_util.async_get_time_zone("Europe/Amsterdam")
    if time_zone is None:
        raise ProviderError("EnergyZero time zone Europe/Amsterdam is unavailable")
    local_date = now.astimezone(time_zone).strftime("%d-%m-%Y")

    async def get(kind: str) -> tuple[PricePoint, ...]:
        payload = await _get_json(
            session,
            ENERGYZERO_URL,
            {
                "date": local_date,
                "interval": "INTERVAL_QUARTER" if kind == "ELECTRICITY" else "INTERVAL_DAY",
                "energyType": f"ENERGY_TYPE_{kind}",
            },
        )
        return parse_energyzero(payload)

    async def empty() -> tuple[PricePoint, ...]:
        return ()

    electricity, gas = await asyncio.gather(
        get("ELECTRICITY") if settings.heat_pump else empty(),
        get("GAS") if settings.boiler else empty(),
    )
    return electricity, gas


async def async_fetch_forecast(
    session: ClientSession, settings: Settings, now: datetime
) -> Forecast:
    prices, weather = await asyncio.gather(
        fetch_energyzero(session, settings, now), fetch_weather(session, settings, now)
    )
    return Forecast(prices[0], prices[1], weather, now, now)
