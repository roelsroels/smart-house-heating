"""Reproduce reported mapping/control failures with local HA states only."""

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
from homeassistant.components.automation import DATA_COMPONENT
from homeassistant.components.climate import ClimateEntityFeature
from homeassistant.core import HomeAssistant

from custom_components.smart_house_heating.config_flow import SmartHouseHeatingFlow, validate_config
from custom_components.smart_house_heating.input_validation import (
    coverage,
    data_timestamp,
    entity_gas_prices,
    entity_prices,
    inspect_electricity,
    mapping_report,
)
from custom_components.smart_house_heating.models import PricePoint, Settings
from custom_components.smart_house_heating.readiness import (
    control_readiness,
    schedule_summary,
    weekly_schedule,
)

NOW = datetime(2026, 12, 2, 15, 5, tzinfo=UTC)
HOUR = NOW.replace(minute=0)


def options(**changes):
    return validate_config(
        {
            "control_mode": "autonomous",
            "autonomous_confirmed": True,
            "electricity_price_entity_id": "sensor.current_price",
            "gas_price_entity_id": "sensor.gas",
            "prices_all_in_confirmed": True,
            "indoor_temperature_entity_id": "sensor.room",
            "heat_pump_entity_id": "climate.airco",
            "boiler_entity_id": "climate.nest",
            "schedule": [
                {"days": [0, 1, 2, 3, 4], "start": "08:00", "end": "22:00", "temperature": 20}
            ],
            **changes,
        }
    )


def records(start=HOUR, count=24, minutes=60):
    return [
        {
            "start": (start + timedelta(minutes=i * minutes)).isoformat(),
            "end": (start + timedelta(minutes=(i + 1) * minutes)).isoformat(),
            "price": 0.25,
        }
        for i in range(count)
    ]


@pytest.fixture
async def home(tmp_path):
    hass = HomeAssistant(str(tmp_path))
    hass.states.async_set(
        "sensor.current_price",
        ".25",
        {"unit_of_measurement": "EUR/kWh", "fetched_at": NOW.isoformat()},
    )
    hass.states.async_set(
        "sensor.gas", "1.20", {"unit_of_measurement": "EUR/m³", "fetched_at": NOW.isoformat()}
    )
    hass.states.async_set("sensor.room", "19", {"unit_of_measurement": "°C"})
    for entity_id in ("climate.airco", "climate.nest"):
        hass.states.async_set(
            entity_id,
            "heat",
            {
                "temperature": 20,
                "hvac_modes": ["heat", "off"],
                "min_temp": 5,
                "max_temp": 30,
                "target_temp_step": 0.5,
                "temperature_unit": "°C",
                "supported_features": ClimateEntityFeature.TARGET_TEMPERATURE,
            },
        )
    for state in hass.states.async_all():
        state.last_reported = NOW
    yield hass
    await hass.async_stop(force=True)


def forecast(hass, **changes):
    state = hass.states.get("sensor.current_price")
    hass.states.async_set(
        state.entity_id, state.state, {**state.attributes, "prices": records(), **changes}
    )
    hass.states.get(state.entity_id).last_reported = NOW
    return hass.states.get(state.entity_id)


async def test_numeric_current_sensor_fails_mapping_and_only_parsed_candidates_are_suggested(home):
    attrs = {
        "unit_of_measurement": "EUR/kWh",
        "fetched_at": NOW.isoformat(),
        "today": records(count=9),
        "tomorrow": records(start=HOUR + timedelta(hours=9), count=15),
    }
    home.states.async_set("sensor.tibber_prices_native", ".25", attrs)
    home.states.async_set(
        "sensor.fake_forecast", ".25", {**attrs, "today": [{"garbage": 1}], "tomorrow": []}
    )
    home.states.async_set("sensor.wrong_units", ".25", {**attrs, "unit_of_measurement": "EUR/MWh"})
    config = options()
    result = mapping_report(home, config, NOW)
    assert not result["ok"]
    assert (
        "This sensor provides the current electricity price, but has no `prices` attribute."
        in result["issues"]
    )
    assert result["value"] == ".25" and result["unit"] == "EUR/kWh"
    assert result["fields"] == [] and result["coverage"]["hours"] == 0
    assert [s["entity_id"] for s in result["suggestions"]] == ["sensor.tibber_prices_native"]
    assert result["suggestions"][0]["coverage_hours"] == 24
    assert config["electricity_price_entity_id"] == "sensor.current_price"


@pytest.mark.parametrize(
    "fetched",
    [
        (NOW - timedelta(hours=2)).isoformat(),
        "broken",
        None,
        (NOW + timedelta(hours=1)).isoformat(),
    ],
)
async def test_declared_fetch_time_cannot_be_replaced_by_a_fresh_report(home, fetched):
    state = forecast(home, fetched_at=fetched)
    assert state.last_reported == NOW
    result = inspect_electricity(state, options(), NOW)
    assert not result["ok"]
    assert any("stale" in msg or "invalid" in msg for msg in result["issues"])
    assert result["last_reported"] == NOW.isoformat()


async def test_report_and_fetch_ages_remain_distinct_and_fallback_is_explicit(home):
    state = forecast(home, fetched_at=(NOW - timedelta(minutes=40)).isoformat())
    result = inspect_electricity(state, options(), NOW)
    assert result["ok"] and result["age_seconds"] == 2400 and result["report_age_seconds"] == 0
    attrs = dict(state.attributes)
    attrs.pop("fetched_at")
    home.states.async_set(state.entity_id, state.state, attrs)
    state = home.states.get(state.entity_id)
    state.last_reported = NOW
    result = inspect_electricity(state, options(), NOW)
    assert result["ok"]
    assert "source fetch time unknown" in result["freshness_basis"]
    assert any("cannot prove" in msg for msg in result["warnings"])


async def test_custom_source_timestamp_attribute_is_supported(home):
    state = forecast(home, refreshed=(NOW - timedelta(minutes=20)).isoformat())
    assert data_timestamp(state, "refreshed")[0] == NOW - timedelta(minutes=20)
    assert (
        inspect_electricity(state, options(electricity_fetched_at_attribute="refreshed"), NOW)[
            "age_seconds"
        ]
        == 1200
    )


@pytest.mark.parametrize(
    "unit,factor,valid",
    [
        ("EUR/kWh", 1, True),
        ("€/kWh", 1, True),
        ("ct/kWh", 0.01, True),
        ("EUR/MWh", 0.001, True),
        ("EUR/MWh", 1, False),
        (None, 1, False),
        ("kWh", 1, False),
    ],
)
async def test_units_are_verified_but_taxes_still_need_confirmation(home, unit, factor, valid):
    state = forecast(home, unit_of_measurement=unit)
    result = inspect_electricity(state, options(electricity_price_factor=factor), NOW)
    assert result["ok"] is valid
    if valid:
        report = mapping_report(home, options(electricity_price_factor=factor), NOW)
        assert any("taxes" in warning for warning in report["warnings"])


async def test_current_quarter_hour_never_becomes_a_full_hour(home):
    state = forecast(
        home, valid_from=HOUR.isoformat(), valid_to=(HOUR + timedelta(minutes=15)).isoformat()
    )
    config = options(electricity_price_attributes="", electricity_interval_minutes=60)
    points = entity_prices(state, config, NOW)
    assert points[0].end - points[0].start == timedelta(minutes=15)
    result = inspect_electricity(state, config, NOW)
    assert not result["ok"] and result["coverage"]["hours"] == 0
    assert any("15-minute" in msg for msg in result["issues"])


async def test_current_price_without_validity_bounds_is_rejected(home):
    state = home.states.get("sensor.current_price")
    with pytest.raises(ValueError, match="explicit validity"):
        entity_prices(state, options(electricity_price_attributes=""), NOW)


async def test_four_quarters_supply_exactly_one_hour(home):
    state = forecast(home, prices=records(count=4, minutes=15))
    result = inspect_electricity(state, options(), NOW)
    assert result["ok"] and result["coverage"]["hours"] == 1
    assert result["coverage"]["status"] == "gap_today"


def test_coverage_distinguishes_today_gap_and_unpublished_tomorrow():
    # Midnight Amsterdam is 23:00 UTC in December.
    through_today = tuple(
        PricePoint(HOUR + timedelta(hours=i), HOUR + timedelta(hours=i + 1), 0.2) for i in range(8)
    )
    assert coverage(through_today, NOW, "Europe/Amsterdam") == {
        "hours": 8,
        "status": "tomorrow_not_published",
        "missing_at": "2026-12-02T23:00:00+00:00",
    }
    gap = through_today[:2] + through_today[3:]
    assert coverage(gap, NOW, "Europe/Amsterdam")["status"] == "gap_today"
    later = through_today + (
        PricePoint(HOUR + timedelta(hours=9), HOUR + timedelta(hours=10), 0.3),
    )
    assert coverage(later, NOW, "Europe/Amsterdam")["status"] == "forecast_gap"


async def test_readiness_lists_all_reported_failures_without_services(home):
    airco = home.states.get("climate.airco")
    home.states.async_set(airco.entity_id, "heat", {**airco.attributes, "min_temp": 18})
    nest = home.states.get("climate.nest")
    home.states.async_set(nest.entity_id, "off", nest.attributes)
    home.states.get("sensor.room").last_reported = NOW - timedelta(seconds=1801)
    with patch.object(type(home.services), "async_call", AsyncMock()) as calls:
        report = control_readiness(home, options(), now=NOW, prices_fresh=True)
    assert not report["ready"]
    messages = "\n".join(i["message"] for i in report["issues"])
    assert "setback 16" in messages and "18–30" in messages
    assert "climate.nest is off" not in messages and "1800-second" in messages
    assert {i["code"] for i in report["issues"]} >= {
        "entity_temperature_limits",
        "stale_indoor_temperature",
    }
    calls.assert_not_awaited()
    assert home.states.get("climate.nest").state == "off"


async def test_future_schedule_step_blocks_even_with_a_valid_current_target(home):
    config = options(
        schedule=[{"days": [6], "start": "08:00", "end": "22:00", "temperature": 21.3}]
    )
    report = control_readiness(home, config, now=NOW, prices_fresh=True)
    assert not report["ready"]
    assert any(
        i["code"] == "entity_temperature_step" and "scheduled target" in i["message"]
        for i in report["issues"]
    )


async def test_readiness_and_weekly_schedule_accept_supported_targets(home):
    report = control_readiness(home, options(), now=NOW, prices_fresh=True)
    assert report["ready"] and report["issues"] == []
    assert report["checked_at"] == NOW.isoformat()
    assert report["expires_at"] == (NOW + timedelta(seconds=60)).isoformat()
    assert (
        "Weekdays: 16 °C 00:00–08:00; 20 °C 08:00–22:00; 16 °C 22:00–24:00"
        in report["schedule_summary"]
    )
    assert "Weekend: 16 °C 00:00–24:00" in report["schedule_summary"]


async def test_central_scope_and_existing_off_automation_are_separate_warnings(home):
    home.data[DATA_COMPONENT] = SimpleNamespace(
        entities=[
            SimpleNamespace(
                entity_id="automation.airco_off",
                raw_config={
                    "actions": [
                        {
                            "choose": [
                                {
                                    "sequence": [
                                        {
                                            "action": "climate.set_hvac_mode",
                                            "target": {"entity_id": "climate.airco"},
                                            "data": {"hvac_mode": "off"},
                                        }
                                    ]
                                }
                            ]
                        }
                    ]
                },
            )
        ]
    )
    report = control_readiness(home, options(), now=NOW, prices_fresh=True)
    assert report["ready"]
    assert any("other rooms" in w for w in report["warnings"])
    assert any("automation.airco_off" in w for w in report["warnings"])
    assert any("inspection is limited" in w for w in report["warnings"])


def test_full_week_preview_splits_sunday_overnight_and_merges_adjacent_targets():
    settings = Settings.from_mapping(
        options(schedule=[{"days": [6], "start": "22:00", "end": "08:00", "temperature": 20}])
    )
    rows = weekly_schedule(settings)
    assert rows[0] == [(0, 480, 20), (480, 1440, 16)]
    assert rows[6] == [(0, 1320, 16), (1320, 1440, 20)]
    assert "Monday: 20 °C 00:00–08:00" in schedule_summary(settings)


async def test_setup_stops_at_missing_forecast_and_does_not_choose_suggestion(home):
    flow = SmartHouseHeatingFlow()
    flow.hass = home
    flow._data = options()
    with patch("custom_components.smart_house_heating.config_flow.datetime") as clock:
        clock.now.return_value = NOW
        result = await flow.async_step_prices(options())
        assert result["step_id"] == "test_mapping"
        assert "no `prices` attribute" in result["description_placeholders"]["results"]
        result = await flow.async_step_test_mapping({"action": "continue"})
        assert result["step_id"] == "test_mapping"
        forecast(home)
        result = await flow.async_step_test_mapping({"action": "retry"})
        assert result["data_schema"]({})["action"] == "continue"
        result = await flow.async_step_test_mapping({"action": "continue"})
        assert result["step_id"] == "schedule"


@pytest.mark.parametrize("step", [None, 0, "unknown"])
async def test_missing_or_invalid_thermostat_step_prevents_readiness(home, step):
    state = home.states.get("climate.airco")
    attrs = dict(state.attributes)
    if step is None:
        attrs.pop("target_temp_step")
    else:
        attrs["target_temp_step"] = step
    home.states.async_set(state.entity_id, state.state, attrs)
    report = control_readiness(home, options(), now=NOW, prices_fresh=True)
    if step is None:
        assert report["ready"]
        assert any("does not report a temperature step" in w for w in report["warnings"])
    else:
        assert not report["ready"] and any(
            i["code"] == "entity_temperature_step" for i in report["issues"]
        )


async def test_republished_gas_uses_actual_fetch_age(home):
    forecast(home)
    state = home.states.get("sensor.gas")
    home.states.async_set(
        state.entity_id,
        state.state,
        {**state.attributes, "fetched_at": (NOW - timedelta(hours=37)).isoformat()},
    )
    home.states.get(state.entity_id).last_reported = NOW
    report = mapping_report(home, options(), NOW)
    assert not report["ok"] and report["gas"]["age_seconds"] == 37 * 3600
    assert any("Gas tariff is stale" in msg for msg in report["issues"])


async def test_zero_gas_carry_still_allows_the_original_current_hour(home):
    forecast(home)
    assert mapping_report(home, options(max_gas_carry_hours=0), NOW)["ok"]


async def test_cached_daily_gas_uses_published_validity_without_rewriting_fetch_time(home):
    forecast(home)
    gas = home.states.get("sensor.gas")
    fetched = NOW - timedelta(hours=40)
    end = HOUR + timedelta(hours=12)
    home.states.async_set(
        gas.entity_id,
        gas.state,
        {
            **gas.attributes,
            "fetched_at": fetched.isoformat(),
            "valid_from": (end - timedelta(days=1)).isoformat(),
            "valid_until": end.isoformat(),
        },
    )
    report = mapping_report(home, options(max_gas_carry_hours=0), NOW)
    assert report["ok"]
    assert report["gas"]["age_seconds"] == 40 * 3600
    assert report["gas"]["fetched_at"] == fetched.isoformat()
    assert report["gas"]["validity_basis"] == "published_interval"


async def test_gas_mapping_reports_both_published_days_without_using_raw_market_cache(home):
    forecast(home)
    gas = home.states.get("sensor.gas")
    boundary = HOUR + timedelta(hours=12)
    current = {
        "start": (boundary - timedelta(days=1)).isoformat(),
        "end": boundary.isoformat(),
        "price": 1.20,
    }
    tomorrow = {
        "start": boundary.isoformat(),
        "end": (boundary + timedelta(days=1)).isoformat(),
        "price": 1.35,
    }
    attrs = {
        **gas.attributes,
        "valid_from": current["start"],
        "valid_until": current["end"],
        "all_in_prices": [current, tomorrow],
        "prices": [{**current, "price": 0.40}, {**tomorrow, "price": 0.55}],
    }
    home.states.async_set(gas.entity_id, gas.state, attrs)
    report = mapping_report(home, options(), NOW)
    assert report["ok"]
    assert report["gas"]["coverage"]["hours"] == 24
    points = entity_gas_prices(home.states.get(gas.entity_id), options(), NOW)
    assert [p.value for p in points] == [1.20, 1.35]
    # Market-price cache rows cannot silently become an all-in forecast.
    attrs.pop("all_in_prices")
    home.states.async_set(gas.entity_id, gas.state, attrs)
    assert len(entity_gas_prices(home.states.get(gas.entity_id), options(), NOW)) == 1


@pytest.mark.parametrize(
    "bad",
    [
        None,
        [{"start": (HOUR + timedelta(hours=12)).isoformat(), "price": 1.35}],
        [
            {
                "start": (HOUR + timedelta(hours=11)).isoformat(),
                "end": (HOUR + timedelta(days=1)).isoformat(),
                "price": 1.35,
            }
        ],
        [
            {
                "start": (HOUR + timedelta(hours=12)).isoformat(),
                "end": (HOUR + timedelta(days=1)).isoformat(),
                "price": "unknown",
            }
        ],
        [
            {
                "start": (HOUR + timedelta(hours=12)).isoformat(),
                "end": (HOUR + timedelta(days=1)).isoformat(),
                "price": 1.35,
                "fetched_at": (NOW + timedelta(minutes=6)).isoformat(),
            }
        ],
        [
            {
                "start": (HOUR - timedelta(hours=12)).isoformat(),
                "end": (HOUR + timedelta(hours=12)).isoformat(),
                "price": 0.40,
            }
        ],
    ],
)
async def test_invalid_or_conflicting_gas_forecast_cannot_enable_control(home, bad):
    forecast(home)
    gas = home.states.get("sensor.gas")
    home.states.async_set(
        gas.entity_id,
        gas.state,
        {
            **gas.attributes,
            "valid_from": (HOUR - timedelta(hours=12)).isoformat(),
            "valid_until": (HOUR + timedelta(hours=12)).isoformat(),
            "all_in_prices": bad,
        },
    )
    assert not mapping_report(home, options(), NOW)["ok"]


@pytest.mark.parametrize(
    "metadata",
    [
        {"valid_from": HOUR.isoformat()},
        {"valid_until": (HOUR + timedelta(days=1)).isoformat()},
        {"valid_from": (HOUR - timedelta(days=1)).isoformat(), "valid_until": NOW.isoformat()},
        {
            "valid_from": (HOUR + timedelta(hours=1)).isoformat(),
            "valid_until": (HOUR + timedelta(days=1)).isoformat(),
        },
        {"valid_from": "invalid", "valid_until": (HOUR + timedelta(days=1)).isoformat()},
        {
            "valid_from": HOUR.isoformat(),
            "valid_until": (HOUR + timedelta(days=1)).isoformat(),
            "fetched_at": (NOW + timedelta(minutes=6)).isoformat(),
        },
    ],
)
async def test_bad_published_gas_validity_cannot_fall_back_to_fresh_report(home, metadata):
    forecast(home)
    gas = home.states.get("sensor.gas")
    home.states.async_set(gas.entity_id, gas.state, {**gas.attributes, **metadata})
    assert not mapping_report(home, options(), NOW)["ok"]


async def test_current_state_is_clipped_to_this_hour_even_with_long_explicit_validity(home):
    state = forecast(
        home, valid_from=HOUR.isoformat(), valid_to=(HOUR + timedelta(days=1)).isoformat()
    )
    points = entity_prices(state, options(electricity_price_attributes=""), NOW)
    assert len(points) == 1 and points[0].end == HOUR + timedelta(hours=1)
    assert coverage(points, NOW, "Europe/Amsterdam")["hours"] == 1


@pytest.mark.parametrize(
    "names,start,end,value,unit,price",
    [
        ("today,tomorrow", "startsAt", "endsAt", "total", "EUR/kWh", 0.25),
        ("raw_today,raw_tomorrow", "start", "end", "value", "ct/kWh", 25),
        ("prices", "start_time", "end_time", "price", "EUR/MWh", 250),
    ],
)
async def test_auto_prices_detect_fields_units_and_keep_source_freshness(
    home, names, start, end, value, unit, price
):
    from custom_components.smart_house_heating.input_validation import resolve_price_options

    rows = [{start: r["start"], end: r["end"], value: price} for r in records()]
    attrs = {names.split(",")[0]: rows, "unit_of_measurement": unit, "fetched_at": NOW.isoformat()}
    if "," in names:
        attrs[names.split(",")[1]] = None  # Tomorrow is not published yet.
    home.states.async_set("sensor.current_price", str(price), attrs)
    config = options(price_format="automatic")
    resolved = resolve_price_options(home, config)
    assert entity_prices(home.states.get("sensor.current_price"), resolved, NOW)[
        0
    ].value == pytest.approx(0.25)
    assert mapping_report(home, config, NOW)["ok"]
    attrs["fetched_at"] = (NOW - timedelta(hours=2)).isoformat()
    home.states.async_set("sensor.current_price", str(price), attrs)
    assert not mapping_report(home, config, NOW)["ok"]
    assert (
        config["electricity_price_attributes"] == "prices"
    )  # Stored/manual fields aren't mutated.


async def test_auto_quarter_prices_preserve_gaps_and_reject_ambiguous_series(home):
    from custom_components.smart_house_heating.input_validation import resolve_price_options

    rows = [{"startsAt": r["start"], "total": r["price"]} for r in records(count=96, minutes=15)]
    rows.pop(5)
    attrs = {
        "today": rows,
        "tomorrow": [],
        "unit_of_measurement": "EUR/kWh",
        "fetched_at": NOW.isoformat(),
    }
    home.states.async_set("sensor.current_price", ".25", attrs)
    config = options(price_format="automatic")
    resolved = resolve_price_options(home, config)
    assert resolved["electricity_interval_minutes"] == 15
    result = mapping_report(home, config, NOW)
    assert result["coverage"]["hours"] == 1 and result["coverage"]["status"] == "gap_today"
    attrs["prices"] = [{**r, "price": 0.9} for r in records()]
    home.states.async_set("sensor.current_price", ".25", attrs)
    assert "conflicting" in mapping_report(home, config, NOW)["issues"][0]


async def test_auto_current_only_and_unknown_units_do_not_create_forecasts(home):
    config = options(price_format="automatic")
    assert not mapping_report(home, config, NOW)["ok"]
    forecast(home, unit_of_measurement="unknown")
    assert not mapping_report(home, config, NOW)["ok"]


async def test_auto_recognition_keeps_explicit_source_timestamp_mapping(home):
    forecast(
        home, fetched_at=NOW.isoformat(), provider_fetched=(NOW - timedelta(hours=2)).isoformat()
    )
    result = mapping_report(
        home,
        options(price_format="automatic", electricity_fetched_at_attribute="provider_fetched"),
        NOW,
    )
    assert not result["ok"] and result["freshness_basis"] == "provider_fetched"


async def test_auto_check_suggests_usable_forecast_without_changing_selection(home):
    home.states.async_set(
        "sensor.tibber_prices_native",
        ".25",
        {
            "today": records(),
            "tomorrow": [],
            "unit_of_measurement": "EUR/kWh",
            "fetched_at": NOW.isoformat(),
        },
    )
    config = options(price_format="automatic")
    report = mapping_report(home, config, NOW)
    assert not report["ok"]
    assert [s["entity_id"] for s in report["suggestions"]] == ["sensor.tibber_prices_native"]
    assert config["electricity_price_entity_id"] == "sensor.current_price"
