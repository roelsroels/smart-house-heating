"""Strict schema, explicit unit conversion and request boundaries."""

from datetime import UTC, datetime, timedelta

import pytest

from custom_components.smart_house_heating.models import Settings
from custom_components.smart_house_heating.providers import (
    ENERGYZERO_URL,
    WEATHER_URL,
    ProviderError,
    async_fetch_forecast,
    fetch_energyzero,
    parse_energyzero,
    parse_entity_electricity,
    parse_weather,
)

NOW = datetime(2026, 12, 2, 14, tzinfo=UTC)


def price_entry(start=NOW, value="0.25", duration=15):
    return {
        "start": start.isoformat(),
        "end": (start + timedelta(minutes=duration)).isoformat(),
        "price": {"value": value},
    }


def test_energyzero_only_uses_all_in_with_vat():
    payload = {"base": [price_entry(value="0.01")], "all_in_with_vat": [price_entry()]}
    result = parse_energyzero(payload)
    assert result[0].value == 0.25
    assert result[0].end - result[0].start == timedelta(minutes=15)
    assert parse_energyzero({"allInWithVat": [price_entry(value="-0.1")]})[0].value == -0.1


@pytest.mark.parametrize(
    "payload",
    [
        {"base": [price_entry()]},
        {"prices": [price_entry()]},
        {"all_in_with_vat": []},
        {"all_in_with_vat": [price_entry(value=None)]},
        {"all_in_with_vat": [price_entry(value=True)]},
        {"all_in_with_vat": [price_entry(value="NaN")]},
        {
            "all_in_with_vat": [
                {"start": "2026-12-02T14:00:00", "end": "2026-12-02T15:00:00", "price": 1}
            ]
        },
        {"all_in_with_vat": [{"start": NOW.isoformat(), "end": NOW.isoformat(), "price": 1}]},
        {"all_in_with_vat": [price_entry(), price_entry()]},
    ],
)
def test_malformed_untaxed_duplicate_or_ambiguous_prices_rejected(payload):
    with pytest.raises(ProviderError):
        parse_energyzero(payload)


def test_entity_forecast_maps_fields_and_price_units_explicitly():
    attributes = {
        "today": [{"from": NOW.isoformat(), "amount": 250}],
        "tomorrow": [{"from": (NOW + timedelta(hours=1)).isoformat(), "amount": -100}],
    }
    result = parse_entity_electricity(
        attributes,
        "today,tomorrow",
        start_key="from",
        value_key="amount",
        interval_minutes=60,
        factor=0.001,
    )
    assert [point.value for point in result] == [0.25, -0.1]
    assert result[0].end == NOW + timedelta(hours=1)


def test_entity_forecast_does_not_invent_missing_tomorrow():
    result = parse_entity_electricity({"today": [price_entry()]}, ["today", "tomorrow"])
    assert len(result) == 1
    assert parse_entity_electricity({"prices": [price_entry()]}, []) == ()


@pytest.mark.parametrize(
    "attributes,kwargs",
    [
        ({"prices": [{"start": NOW.isoformat(), "price": None}]}, {}),
        ({"prices": [{"start": NOW.isoformat(), "price": float("inf")}]}, {}),
        ({"prices": [price_entry(), price_entry()]}, {}),
        ({"prices": "not a list"}, {}),
        ({"prices": [price_entry()]}, {"factor": 0}),
        ({"prices": [price_entry()]}, {"factor": True}),
        ({"prices": [price_entry()]}, {"interval_minutes": 0}),
    ],
)
def test_entity_forecast_rejects_bad_data(attributes, kwargs):
    with pytest.raises(ProviderError):
        parse_entity_electricity(attributes, ["prices"], **kwargs)


def weather_payload():
    return {
        "hourly": {
            "time": [NOW.timestamp(), (NOW + timedelta(hours=1)).timestamp()],
            "temperature_2m": [8, 9],
        },
        "hourly_units": {"temperature_2m": "°C"},
    }


def test_weather_uses_utc_epoch_and_celsius():
    result = parse_weather(weather_payload())
    assert result[0].start == NOW
    assert result[1].value == 9
    assert result[1].end == NOW + timedelta(hours=2)


@pytest.mark.parametrize(
    "payload",
    [
        {"hourly": {"time": [NOW.timestamp()], "temperature_2m": []}},
        {"hourly": {"time": [NOW.timestamp()], "temperature_2m": [None]}},
        {"hourly": {"time": ["2026-12-02T14:00"], "temperature_2m": [8]}},
        {"hourly": {"time": [NOW.timestamp(), NOW.timestamp()], "temperature_2m": [8, 8]}},
        {**weather_payload(), "hourly_units": {"temperature_2m": "°F"}},
    ],
)
def test_weather_rejects_missing_invalid_or_duplicate_temperatures(payload):
    with pytest.raises(ProviderError):
        parse_weather(payload)


class Response:
    def __init__(self, data):
        self.data = data

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_args):
        return False

    def raise_for_status(self):
        return None

    async def json(self):
        return self.data


class Session:
    def __init__(self):
        self.calls = []

    def get(self, url, **kwargs):
        self.calls.append((url, kwargs))
        return Response(
            weather_payload() if url == WEATHER_URL else {"all_in_with_vat": [price_entry()]}
        )


async def test_requests_are_fixed_https_bounded_and_include_tomorrow_when_published():
    session = Session()
    forecast = await async_fetch_forecast(session, Settings(), NOW)
    assert forecast.prices_fetched_at == NOW
    assert len(session.calls) == 3
    assert {url for url, _ in session.calls} == {WEATHER_URL, ENERGYZERO_URL}
    for _, kwargs in session.calls:
        assert kwargs["timeout"].total == 20
    electricity = next(
        kwargs["params"]
        for url, kwargs in session.calls
        if url == ENERGYZERO_URL and kwargs["params"]["energyType"] == "ENERGY_TYPE_ELECTRICITY"
    )
    assert electricity["interval"] == "INTERVAL_QUARTER"
    assert electricity["date"] == "02-12-2026"
    weather = next(kwargs["params"] for url, kwargs in session.calls if url == WEATHER_URL)
    assert weather["timeformat"] == "unixtime"
    assert weather["timezone"] == "GMT"


async def test_disabled_source_does_not_fetch_its_price():
    session = Session()
    settings = Settings.from_mapping({"boiler_enabled": False})
    electricity, gas = await fetch_energyzero(session, settings, NOW)
    assert electricity
    assert not gas
    assert len(session.calls) == 1


@pytest.mark.parametrize(
    "at, expected_date",
    [
        (datetime(2026, 3, 28, 23, 30, tzinfo=UTC), "29-03-2026"),
        (datetime(2026, 3, 29, 22, 30, tzinfo=UTC), "30-03-2026"),
        (datetime(2026, 10, 24, 22, 30, tzinfo=UTC), "25-10-2026"),
        (datetime(2026, 10, 25, 23, 30, tzinfo=UTC), "26-10-2026"),
    ],
)
async def test_energyzero_loads_cold_zone_off_loop_and_keeps_dutch_date(
    at,
    expected_date,
    guard_cold_time_zone_reads,
):
    # Construct settings first; the provider must independently handle a cold
    # Amsterdam cache even when the heating schedule uses a different zone.
    settings = Settings(timezone="America/New_York")
    reads = guard_cold_time_zone_reads()
    session = Session()
    await fetch_energyzero(session, settings, at)
    assert reads
    assert all(call[1]["params"]["date"] == expected_date for call in session.calls)
