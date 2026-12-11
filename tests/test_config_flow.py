"""Exercise real Home Assistant selectors and flows without live devices."""

from datetime import UTC, datetime, timedelta
from types import MappingProxyType

import probatio as vol
import pytest
from homeassistant.config_entries import ConfigEntries, ConfigEntry
from homeassistant.core import HomeAssistant

from custom_components.smart_house_heating.config_flow import (
    UI_GROUPS,
    SmartHouseHeatingFlow,
    SmartHouseHeatingOptionsFlow,
    schema,
    ui_schema,
    validate_config,
)
from custom_components.smart_house_heating.const import DOMAIN


@pytest.fixture
async def flow_hass(tmp_path):
    """Use HA's real config manager; do not start integrations or network I/O."""
    hass = HomeAssistant(str(tmp_path))
    hass.config.latitude = 52.37
    hass.config.longitude = 4.9
    hass.config.time_zone = "Europe/Amsterdam"
    hass.config_entries = ConfigEntries(hass, {})
    start = datetime.now(UTC).replace(minute=0, second=0, microsecond=0)
    prices = [
        {
            "start": (start + timedelta(hours=i)).isoformat(),
            "from": (start + timedelta(hours=i)).isoformat(),
            "end": (start + timedelta(hours=i + 1)).isoformat(),
            "price": 0.2,
            "amount": 200,
        }
        for i in range(24)
    ]
    for entity_id in ("sensor.electricity", "sensor.power"):
        hass.states.async_set(
            entity_id,
            ".2",
            {"prices": prices, "today": prices, "tomorrow": [], "unit_of_measurement": "EUR/kWh"},
        )
    hass.states.async_set("sensor.gas", "1.2", {"unit_of_measurement": "EUR/m³"})
    yield hass
    await hass.async_stop()


def ha_prices(**overrides):
    return {
        "price_source": "home_assistant",
        "electricity_price_entity_id": "sensor.electricity",
        "gas_price_entity_id": "sensor.gas",
        "prices_all_in_confirmed": True,
        **overrides,
    }


def options_flow(hass, data, options=None):
    entry = ConfigEntry(
        domain=DOMAIN,
        version=1,
        minor_version=1,
        data=validate_config(data),
        options=options or {},
        source="user",
        title="Room",
        unique_id=None,
        discovery_keys=MappingProxyType({}),
        subentries_data=[],
    )
    # Register an existing unloaded entry without invoking async_setup.
    hass.config_entries._entries[entry.entry_id] = entry
    flow = SmartHouseHeatingOptionsFlow()
    flow.hass = hass
    flow.handler = entry.entry_id
    return flow


async def complete_review(flow, result):
    if result.get("step_id") == "control":
        result = await flow.async_step_control(
            {"control_mode": "advice", "autonomous_confirmed": False}
        )
    if result.get("step_id") == "test_mapping":
        assert result["data_schema"]({})["action"] == "continue", result["description_placeholders"]
        result = await flow.async_step_test_mapping({"action": "continue"})
    if result.get("step_id") == "control_readiness":
        result = await flow.async_step_control_readiness(
            {"action": "finish", "save_advisory": True}
        )
    return result


def native_payload(step, values):
    result = dict(values)
    for group, names in UI_GROUPS.get(step, {}).items():
        selected = {name: result.pop(name) for name in names if name in result}
        if selected:
            result[group] = selected
    return result


async def initial_flow(hass, step_data):
    flow = SmartHouseHeatingFlow()
    flow.hass = hass
    result = await flow.async_step_user()
    visited = []
    for _ in range(8):
        if result["type"] != "form":
            break
        assert not result["errors"], result
        step = result["step_id"]
        visited.append(step)
        # Submit the real selectors' validated data, including their defaults.
        payload = result["data_schema"](native_payload(step, step_data.get(step, {})))
        result = await getattr(flow, f"async_step_{step}")(payload)
    if result["type"] == "menu" and result["step_id"] == "schedule":
        visited.append("schedule")
        for window in step_data.get("schedule", []):
            form = await flow.async_step_add_window()
            result = await flow.async_step_window(form["data_schema"](window))
            assert result["type"] == "menu", result
        result = await flow.async_step_finish()
    return flow, await complete_review(flow, result), visited


@pytest.mark.parametrize("section", ["user", "room", "sources", "prices"])
def test_real_selector_schemas_are_constructible_and_supply_defaults(section):
    result = schema(section, {})({})
    assert isinstance(result, dict)
    assert "automatic_control" not in result


def test_price_form_preserves_small_explicit_conversion_factors():
    values = schema("prices", {})(
        {
            "electricity_price_factor": 0.001,
            "gas_price_factor": 0.01,
            "prices_all_in_confirmed": True,
        }
    )
    assert values["electricity_price_factor"] == 0.001
    assert values["gas_price_factor"] == 0.01


def test_source_form_has_editable_website_example_profiles():
    values = schema("sources", {})({})
    assert values["heat_pump_name"] == "Heat pump (Airco)"
    assert values["heat_pump_model"] == "Mitsubishi SCM40ZS-W"
    assert values["heat_pump_capacity_kw"] == 4.5
    assert values["cop_correction"] == 100
    assert values["boiler_name"] == "Gas/CV heating"
    assert values["boiler_model"] == "Intergas 28/24A"
    assert values["boiler_efficiency"] == 0.90
    assert values["gas_energy_kwh_m3"] == 9.77


def test_price_source_select_rejects_unsupported_provider():
    with pytest.raises(vol.Invalid):
        schema("user", {})({"price_source": "arbitrary_http_url"})


def test_energyzero_form_does_not_request_home_assistant_sensor_mappings():
    fields = schema("prices", {"price_source": "energyzero"})({})
    assert "electricity_price_entity_id" not in fields
    assert "prices_all_in_confirmed" not in fields
    assert "electricity_surcharge" in fields


@pytest.mark.parametrize(
    "bad",
    [
        {"electricity_price_factor": 0},
        {"electricity_price_factor": -1},
        {"electricity_price_factor": float("nan")},
        {"electricity_price_factor": True},
        {"electricity_price_factor": 1001},
        {"gas_price_factor": float("inf")},
        {"gas_price_factor": "0.01"},
        {"electricity_price_attributes": None},
        {"electricity_price_attributes": ", ,"},
        {"electricity_start_key": ""},
        {"electricity_value_key": 42},
        {"electricity_end_key": None},
        {"prices_all_in_confirmed": False},
        {"prices_all_in_confirmed": "true"},
        {"electricity_price_entity_id": "switch.price"},
        {"electricity_price_entity_id": "sensor."},
        {"gas_price_entity_id": "sensor.gas.bad"},
        {"indoor_temperature_entity_id": "switch.room"},
        {"inside_temperature": float("nan")},
        {"inside_temperature": True},
        {"inside_temperature": 41},
        {"indoor_max_age_seconds": 0},
        {"min_dwell_seconds": -1},
        {"electricity_interval_minutes": 0},
        {"price_source": "unknown"},
        {"name": "  "},
        {"heat_pump_model": None},
        {"boiler_model": True},
        {"min_temperature": 20, "max_temperature": 20, "setback_temperature": 20},
    ],
)
def test_manual_configuration_rejects_invalid_safety_and_price_values(bad):
    with pytest.raises(ValueError):
        validate_config(ha_prices(**bad))


def test_current_price_only_and_missing_end_mapping_are_explicitly_configurable():
    result = validate_config(ha_prices(electricity_price_attributes="", electricity_end_key=""))
    assert result["electricity_price_attributes"] == ""
    assert result["electricity_end_key"] == ""


async def test_complete_initial_flow_energyzero_is_advisory_and_uses_ha_location(flow_hass):
    _flow, result, visited = await initial_flow(
        flow_hass,
        {
            "user": {"name": "Living room", "price_source": "energyzero"},
        },
    )
    assert visited == ["user", "sources", "room", "schedule"]
    result = await complete_review(_flow, result)
    assert result["type"] == "create_entry"
    assert result["title"] == "Living room"
    data = result["data"]
    assert data["latitude"] == 52.37
    assert data["timezone"] == "Europe/Amsterdam"
    assert data["heat_pump_capacity_kw"] == 4.5
    assert data["heat_pump_model"] == "Mitsubishi SCM40ZS-W"
    assert data["boiler_efficiency"] == 0.90
    assert data["boiler_model"] == "Intergas 28/24A"
    assert "heat_pump_entity_id" not in data
    assert "indoor_temperature_entity_id" not in data
    assert "automatic_control" not in data


async def test_complete_initial_flow_uses_existing_ha_prices(flow_hass):
    state = flow_hass.states.get("sensor.power")
    flow_hass.states.async_set(
        state.entity_id, "200", {**state.attributes, "unit_of_measurement": "EUR/MWh"}
    )
    _flow, result, _visited = await initial_flow(
        flow_hass,
        {
            "user": {"price_source": "home_assistant"},
            "prices": {
                "electricity_price_entity_id": "sensor.power",
                "gas_price_entity_id": "sensor.gas",
                "prices_all_in_confirmed": True,
            },
            "schedule": [
                {
                    "days": ["0", "1", "2", "3", "4"],
                    "start": "07:00:00",
                    "end": "22:00:00",
                    "temperature": 21,
                }
            ],
        },
    )
    result = await complete_review(_flow, result)
    assert result["type"] == "create_entry"
    assert result["data"]["electricity_price_entity_id"] == "sensor.power"
    from custom_components.smart_house_heating.input_validation import resolve_price_options

    assert result["data"]["price_format"] == "automatic"
    assert resolve_price_options(flow_hass, result["data"])["electricity_price_factor"] == 0.001
    assert result["data"]["schedule"][0]["temperature"] == 21
    assert "schedule_json" not in result["data"]


async def test_hp_only_initial_flow_needs_no_gas_sensor(flow_hass):
    _flow, result, _visited = await initial_flow(
        flow_hass,
        {
            "sources": {"boiler_enabled": False},
            "prices": {
                "electricity_price_entity_id": "sensor.power",
                "prices_all_in_confirmed": True,
            },
        },
    )
    result = await complete_review(_flow, result)
    assert result["type"] == "create_entry"
    assert result["data"]["boiler_enabled"] is False
    assert "gas_price_entity_id" not in result["data"]


async def test_missing_price_mapping_stays_on_prices_and_is_repairable(flow_hass):
    flow = SmartHouseHeatingFlow()
    flow.hass = flow_hass
    await flow.async_step_user({"name": "Room", "price_source": "home_assistant"})
    await flow.async_step_sources({})
    result = await flow.async_step_room({})
    assert result["step_id"] == "prices"
    result = await flow.async_step_prices({})
    assert result["step_id"] == "prices"
    assert result["errors"] == {"base": "invalid_configuration"}
    result = await flow.async_step_prices(ha_prices())
    assert result["step_id"] == "test_mapping"
    result = await flow.async_step_test_mapping({"action": "continue"})
    assert result["step_id"] == "schedule"


async def test_initial_invalid_name_is_repairable_at_first_step(flow_hass):
    flow = SmartHouseHeatingFlow()
    flow.hass = flow_hass
    result = await flow.async_step_user({"name": " ", "price_source": "energyzero"})
    assert result["step_id"] == "user"
    assert result["errors"]
    assert (await flow.async_step_user({"name": "Room", "price_source": "energyzero"}))[
        "step_id"
    ] == "sources"


async def test_graphical_schedule_adds_overnight_window_and_rejects_overlap(flow_hass):
    flow = SmartHouseHeatingFlow()
    flow.hass = flow_hass
    await flow.async_step_user({"name": "Room", "price_source": "energyzero"})
    result = await flow.async_step_schedule()
    assert result["menu_options"] == ["add_window", "finish"]
    form = await flow.async_step_add_window()
    result = await flow.async_step_window(
        form["data_schema"](
            {"days": ["0"], "start": "22:30:00", "end": "06:30:00", "temperature": 21}
        )
    )
    assert result["type"] == "menu"
    assert result["menu_options"] == ["add_window", "edit_window", "remove_window", "finish"]
    assert "22:30" in result["description_placeholders"]["windows"]
    await flow.async_step_add_window()
    result = await flow.async_step_window(
        {"days": ["1"], "start": "06:00:00", "end": "07:00:00", "temperature": 20}
    )
    assert result["step_id"] == "window"
    assert result["errors"]
    # Repair the rejected window without losing the first one.
    result = await flow.async_step_window(
        {"days": ["1"], "start": "07:00:00", "end": "08:00:00", "temperature": 20}
    )
    assert result["type"] == "menu"
    saved = await complete_review(flow, await flow.async_step_finish())
    assert len(saved["data"]["schedule"]) == 2
    assert saved["data"]["schedule"][0]["days"] == [0]
    assert saved["data"]["schedule"][0]["start"] == "22:30"


@pytest.mark.parametrize(
    "bad",
    [
        {"days": []},
        {"days": [True]},
        {"days": ["7"]},
        {"start": "07:00:05"},
        {"end": "07:00"},
        {"temperature": 15},
        {"temperature": 25},
        {"temperature": float("nan")},
    ],
)
async def test_graphical_schedule_rejects_invalid_window_without_saving(flow_hass, bad):
    flow = options_flow(flow_hass, {"price_source": "energyzero"})
    await flow.async_step_add_window()
    result = await flow.async_step_window(
        {"days": ["0"], "start": "07:00", "end": "22:00", "temperature": 21, **bad}
    )
    assert result["step_id"] == "window"
    assert result["errors"] == {"base": "invalid_configuration"}
    assert flow.config_entry.data["schedule"] == []


async def test_graphical_schedule_edit_and_remove_are_transactional(flow_hass):
    original = [{"days": [0], "start": "07:00", "end": "22:00", "temperature": 21}]
    flow = options_flow(flow_hass, {"price_source": "energyzero", "schedule": original})
    menu = await flow.async_step_schedule()
    assert "Mon" in menu["description_placeholders"]["windows"]
    choose = await flow.async_step_edit_window()
    assert choose["data_schema"]({"window": "0"}) == {"window": "0"}
    form = await flow.async_step_edit_window({"window": "0"})
    assert form["step_id"] == "window"
    payload = form["data_schema"]({"days": ["0", "1"], "temperature": 22})
    assert (await flow.async_step_window(payload))["type"] == "menu"
    assert flow.config_entry.data["schedule"] == original
    result = await complete_review(flow, await flow.async_step_finish())
    assert len(result["data"]["schedule"]) == 1
    assert result["data"]["schedule"][0]["temperature"] == 22
    assert result["data"]["schedule"][0]["days"] == [0, 1]
    # Removal is also copied until the user finishes.
    choose = await flow.async_step_remove_window()
    result = await flow.async_step_remove_window(choose["data_schema"]({"window": "0"}))
    assert result["menu_options"] == ["add_window", "finish"]
    assert flow.config_entry.data["schedule"] == original
    assert (await complete_review(flow, await flow.async_step_finish()))["data"]["schedule"] == []


async def test_graphical_schedule_bad_selection_returns_repairable_form(flow_hass):
    flow = options_flow(
        flow_hass,
        {
            "price_source": "energyzero",
            "schedule": [{"days": [0], "start": "07:00", "end": "22:00", "temperature": 21}],
        },
    )
    result = await flow.async_step_edit_window({"window": "9"})
    assert result["step_id"] == "edit_window"
    assert result["errors"]
    result = await flow.async_step_remove_window({"window": "bad"})
    assert result["step_id"] == "remove_window"
    assert result["errors"]


async def test_options_provider_change_collects_prices_and_preserves_room_profile(flow_hass):
    flow = options_flow(
        flow_hass,
        {
            "price_source": "energyzero",
            "name": "Room",
            "heat_pump_capacity_kw": 3.7,
            "heat_pump_model": "Custom heat pump",
            "boiler_model": "Custom gas heating",
            "heat_pump_entity_id": "climate.airco",
            "boiler_entity_id": "climate.boiler",
            "room_area_m2": 45,
        },
        options={"cop_correction": 83},
    )
    menu = await flow.async_step_init()
    assert menu["type"] == "menu"
    result = await flow.async_step_user({"name": "New room", "price_source": "home_assistant"})
    assert result["step_id"] == "prices"
    result = await flow.async_step_prices({})
    assert result["step_id"] == "prices"
    assert result["errors"]
    result = await flow.async_step_prices(ha_prices())
    result = await complete_review(flow, result)
    assert result["type"] == "create_entry"
    data = result["data"]
    assert data["name"] == "New room"
    assert data["price_source"] == "home_assistant"
    assert data["heat_pump_capacity_kw"] == 3.7
    assert data["heat_pump_model"] == "Custom heat pump"
    assert data["boiler_model"] == "Custom gas heating"
    assert data["heat_pump_entity_id"] == "climate.airco"
    assert data["boiler_entity_id"] == "climate.boiler"
    assert data["cop_correction"] == 83
    assert data["room_area_m2"] == 45


async def test_options_enabling_boiler_collects_missing_gas_mapping(flow_hass):
    flow = options_flow(
        flow_hass,
        ha_prices(boiler_enabled=False, gas_price_entity_id=None),
    )
    result = await flow.async_step_sources(
        {
            "boiler_enabled": True,
            "boiler_name": "New boiler",
            "boiler_model": "Custom gas heating",
            "boiler_efficiency": 0.92,
            "boiler_entity_id": "climate.boiler",
            "heat_pump_entity_id": "climate.hp",
        }
    )
    assert result["step_id"] == "prices"
    result = await flow.async_step_prices(ha_prices())
    result = await complete_review(flow, result)
    assert result["type"] == "create_entry"
    assert result["data"]["boiler_enabled"] is True
    assert result["data"]["boiler_efficiency"] == 0.92
    assert result["data"]["boiler_model"] == "Custom gas heating"
    assert result["data"]["boiler_entity_id"] == "climate.boiler"


async def test_options_can_clear_optional_entity_mapping(flow_hass):
    flow = options_flow(
        flow_hass,
        {"price_source": "energyzero", "indoor_temperature_entity_id": "sensor.indoor"},
    )
    result = await flow.async_step_room({"target_temperature": 21})
    result = await complete_review(flow, result)
    assert result["type"] == "create_entry"
    assert "indoor_temperature_entity_id" not in result["data"]


async def test_profile_model_can_be_changed_or_left_empty_in_ui(flow_hass):
    flow = options_flow(flow_hass, {"price_source": "energyzero"})
    form = await flow.async_step_heat_pump_profile()
    payload = form["data_schema"](
        {"heat_pump_model": "Another model", "heat_pump_capacity_kw": 3.2}
    )
    result = await flow.async_step_heat_pump_profile(payload)
    result = await complete_review(flow, result)
    assert result["type"] == "create_entry"
    assert result["data"]["heat_pump_model"] == "Another model"
    assert result["data"]["heat_pump_capacity_kw"] == 3.2
    form = await flow.async_step_gas_profile()
    result = await flow.async_step_gas_profile(form["data_schema"]({"boiler_model": ""}))
    assert (await complete_review(flow, result))["data"]["boiler_model"] == ""


async def test_options_reject_duplicate_climates_on_sources_form(flow_hass):
    flow = options_flow(flow_hass, {"price_source": "energyzero"})
    result = await flow.async_step_sources(
        {"heat_pump_entity_id": "climate.same", "boiler_entity_id": "climate.same"}
    )
    assert result["step_id"] == "sources"
    assert result["errors"]


async def test_read_only_configure_checks_return_without_saving_or_reload(flow_hass):
    flow = options_flow(flow_hass, ha_prices())
    menu = await flow.async_step_init()
    assert "advanced" in menu["menu_options"]
    details = await flow.async_step_input_details()
    assert "Source fetched" in details["description_placeholders"]["results"]
    assert (await flow.async_step_input_details({}))["step_id"] == "advanced"
    form = await flow.async_step_test_mapping()
    assert form["step_id"] == "test_mapping"
    result = await flow.async_step_test_mapping({"action": "continue"})
    assert result["step_id"] == "control_readiness"
    result = await flow.async_step_control_readiness({"action": "finish"})
    assert result["type"] == "menu" and result["step_id"] == "init"
    assert not flow.config_entry.options


async def test_blocked_controls_require_explicit_advisory_save_and_keep_mapping_repairable(
    flow_hass,
):
    flow = options_flow(flow_hass, ha_prices(control_mode="autonomous", autonomous_confirmed=True))
    result = await flow.async_step_room({"target_temperature": 21})
    assert result["step_id"] == "control_readiness"
    assert "Control blocked" in result["description_placeholders"]["results"]
    assert "Every day: 21 °C 00:00–24:00" in result["description_placeholders"]["schedule"]
    result = await flow.async_step_control_readiness({"action": "finish"})
    assert result["step_id"] == "control_readiness"
    result = await flow.async_step_control_readiness({"action": "test_mapping"})
    assert result["step_id"] == "test_mapping"
    await flow.async_step_test_mapping({"action": "continue"})
    saved = await flow.async_step_control_readiness({"action": "finish", "save_advisory": True})
    assert saved["type"] == "create_entry" and "automatic_control" not in saved["data"]


async def test_autonomous_permission_screen_requires_ack_and_saves_selection(flow_hass):
    flow = options_flow(flow_hass, ha_prices())
    form = await flow.async_step_control()
    assert form["step_id"] == "control"
    rejected = await flow.async_step_control(
        {"control_mode": "autonomous", "autonomous_confirmed": False}
    )
    assert rejected["errors"] == {"base": "autonomous_confirmation_required"}
    mode_field = next(key for key in rejected["data_schema"].schema if key.schema == "control_mode")
    assert mode_field.default() == "autonomous"
    accepted = await flow.async_step_control(
        {"control_mode": "autonomous", "autonomous_confirmed": True}
    )
    assert accepted["step_id"] == "control_readiness"
    saved = await complete_review(flow, accepted)
    assert saved["data"]["control_mode"] == "autonomous" and saved["data"]["autonomous_confirmed"]


async def test_basic_forms_are_small_and_advanced_defaults_survive_round_trip(flow_hass):
    from custom_components.smart_house_heating.config_flow import BASIC_FIELDS

    flow = options_flow(
        flow_hass,
        ha_prices(
            heat_pump_capacity_kw=3.7, electricity_start_key="start", indoor_max_age_seconds=600
        ),
    )
    for name in ("room", "sources", "prices"):
        form = await getattr(flow, f"async_step_{name}")()
        assert {k.schema for k in form["data_schema"].schema} == set(BASIC_FIELDS[name])
    for name in ("heat_pump_profile", "gas_profile", "safety", "room_estimate", "custom_prices"):
        form = await getattr(flow, f"async_step_{name}")()
        fields = form["data_schema"]({})
        assert fields  # Native fields have real, prefilled defaults, without empty nested sections.
        if name == "heat_pump_profile":
            from homeassistant.helpers.config_validation import custom_serializer

            serialized = vol.to_field_list(form["data_schema"], custom_serializer=custom_serializer)
            assert (
                next(item for item in serialized if item["name"] == "heat_pump_capacity_kw")[
                    "default"
                ]
                == 3.7
            )
            assert fields["heat_pump_capacity_kw"] == 3.7
    saved = await complete_review(flow, await flow.async_step_room({"target_temperature": 21}))
    assert saved["data"]["heat_pump_capacity_kw"] == 3.7
    assert saved["data"]["indoor_max_age_seconds"] == 600
    assert saved["data"]["electricity_start_key"] == "start"


async def test_setup_reuses_mapped_temperature_and_labels_and_weather(flow_hass):
    flow_hass.states.async_set(
        "climate.airco",
        "off",
        {
            "friendly_name": "Living room AC",
            "current_temperature": 19.2,
            "temperature_unit": "°C",
            "min_temp": 18,
            "max_temp": 30,
        },
    )
    flow_hass.states.async_set(
        "weather.home", "cloudy", {"temperature_unit": "°C", "supported_features": 2}
    )
    flow = SmartHouseHeatingFlow()
    flow.hass = flow_hass
    await flow.async_step_user({"name": "Living room", "price_source": "home_assistant"})
    from unittest.mock import MagicMock, patch

    registry = MagicMock()
    registry.async_get.return_value = None
    with patch(
        "custom_components.smart_house_heating.ha_inputs.er.async_get", return_value=registry
    ):
        form = await flow.async_step_sources(
            {"heat_pump_entity_id": "climate.airco", "boiler_enabled": False}
        )
    assert form["step_id"] == "room"
    values = form["data_schema"]({})
    assert values["indoor_temperature_entity_id"] == "climate.airco"
    assert values["setback_temperature"] == 18
    assert flow._data["heat_pump_name"] == "Living room AC"
    assert flow._data["weather_entity_id"] == "weather.home"


async def test_custom_forecast_can_be_repaired_during_initial_setup(flow_hass):
    state = flow_hass.states.get("sensor.power")
    flow_hass.states.async_set(
        state.entity_id,
        state.state,
        {
            "unit_of_measurement": "EUR/kWh",
            "unusual": [
                {"from": r["start"], "until": r["end"], "cost": r["price"]}
                for r in state.attributes["prices"]
            ],
        },
    )
    flow = SmartHouseHeatingFlow()
    flow.hass = flow_hass
    await flow.async_step_user({"name": "Room", "price_source": "home_assistant"})
    await flow.async_step_sources({})
    await flow.async_step_room({})
    form = await flow.async_step_prices(ha_prices(electricity_price_entity_id="sensor.power"))
    assert form["data_schema"]({})["action"] == "edit_prices"
    custom = await flow.async_step_test_mapping({"action": "custom_format"})
    payload = custom["data_schema"](
        {
            "electricity_price_attributes": "unusual",
            "electricity_start_key": "from",
            "electricity_end_key": "until",
            "electricity_value_key": "cost",
        }
    )
    good = await flow.async_step_custom_prices(payload)
    assert good["data_schema"]({})["action"] == "continue"
    assert flow._data["price_format"] == "custom"
    assert (await flow.async_step_test_mapping({"action": "continue"}))["step_id"] == "schedule"


async def test_heating_test_requires_confirmation_then_shows_progress_and_results(flow_hass):
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    flow = options_flow(flow_hass, ha_prices())
    import asyncio

    gate = asyncio.Event()

    async def device_test(*args):
        await gate.wait()
        return ["climate.airco: Off acknowledged"]

    runtime = SimpleNamespace(
        controller=SimpleNamespace(armed=False, recovery_pending=False, testing=False),
        async_test_controls=AsyncMock(side_effect=device_test),
    )
    flow.config_entry.runtime_data = runtime
    form = await flow.async_step_test_heating()
    assert form["step_id"] == "test_heating" and not runtime.async_test_controls.called
    form = await flow.async_step_test_heating({"confirm": False})
    assert form["errors"]["base"] == "test_confirmation_required"
    progress = await flow.async_step_test_heating({"confirm": True})
    assert progress["step_id"] == "test_running"
    gate.set()
    await flow._heating_test_task
    completed = await flow.async_step_test_running()
    assert completed["step_id"] == "test_results"
    results = await flow.async_step_test_results()
    assert "Off acknowledged" in results["description_placeholders"]["results"]
    assert (await flow.async_step_test_results({}))["step_id"] == "init"
    assert not flow.config_entry.options


def test_dwell_can_be_disabled_in_advanced_control_limits_and_saved_values_are_retained():
    assert validate_config(ha_prices())["min_dwell_seconds"] == 0
    controls = ui_schema("safety", {})
    assert controls({})["min_dwell_seconds"] == 0
    assert controls({"min_dwell_seconds": 0})["min_dwell_seconds"] == 0
    assert validate_config(ha_prices(min_dwell_seconds=0))["min_dwell_seconds"] == 0
    assert ui_schema("safety", {"min_dwell_seconds": 900})({})["min_dwell_seconds"] == 900
    assert validate_config(ha_prices(min_dwell_seconds=900))["min_dwell_seconds"] == 900
    with pytest.raises(vol.Invalid):
        controls({"min_dwell_seconds": -1})


async def test_mapping_loads_uncached_user_zone_before_validation(
    flow_hass, guard_cold_time_zone_reads
):
    state = flow_hass.states.get("sensor.electricity")
    prices = state.attributes["prices"][:3]
    flow_hass.states.async_set(
        state.entity_id,
        state.state,
        {**state.attributes, "prices": prices, "today": prices, "tomorrow": []},
    )
    flow = SmartHouseHeatingFlow()
    flow.hass = flow_hass
    flow._data = ha_prices(timezone="Pacific/Chatham")
    reads = guard_cold_time_zone_reads()
    result = await flow.async_step_test_mapping()
    missing = datetime.fromisoformat(prices[-1]["end"]).astimezone(flow._time_zones[1])
    assert (
        f"Prices available until {missing:%a %H:%M}."
        in result["description_placeholders"]["results"]
    )
    assert len(reads) >= 2  # Default and configured zones both started cold.
    assert (await flow.async_step_control_readiness())["step_id"] == "control_readiness"


async def test_entry_setup_loads_cold_zones_before_model_validation(
    flow_hass,
    guard_cold_time_zone_reads,
    monkeypatch,
):
    from unittest.mock import AsyncMock, MagicMock

    from custom_components.smart_house_heating import (
        async_setup_entry,
        coordinator,
        frontend_registration,
    )
    from custom_components.smart_house_heating.models import Settings

    raw = ha_prices(timezone="Pacific/Chatham")
    entry = ConfigEntry(
        domain=DOMAIN,
        version=1,
        minor_version=1,
        data=raw,
        options={},
        source="user",
        title="Cold zone",
        unique_id=None,
        discovery_keys=MappingProxyType({}),
        subentries_data=[],
    )
    runtime = MagicMock(async_initialize=AsyncMock())

    def create_runtime(hass, config_entry, options, *, time_zones):
        runtime.time_zones = time_zones
        runtime.settings = Settings.from_mapping(options)
        return runtime

    monkeypatch.setattr(coordinator, "HeatingCoordinator", create_runtime)
    monkeypatch.setattr(frontend_registration, "async_register_frontend", AsyncMock())
    monkeypatch.setattr(flow_hass.config_entries, "async_forward_entry_setups", AsyncMock())
    reads = guard_cold_time_zone_reads()
    assert await async_setup_entry(flow_hass, entry)
    assert len(reads) >= 2
    assert runtime.settings.timezone == "Pacific/Chatham"
    assert str(runtime.time_zones[1]) == "Pacific/Chatham"
    runtime.async_start.assert_called_once()


@pytest.mark.parametrize("name", ["Invalid/TimeZone", "", None, True])
async def test_unknown_or_invalid_timezone_is_rejected(name):
    from custom_components.smart_house_heating.timezones import async_load_time_zones

    with pytest.raises(ValueError):
        await async_load_time_zones(name)
