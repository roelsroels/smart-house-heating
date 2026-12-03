"""UI setup and options; configuration never enables heating control."""

import math
import re
from copy import deepcopy
from datetime import UTC, datetime
from typing import Any

import probatio as vol
from homeassistant import config_entries
from homeassistant.core import callback
from homeassistant.data_entry_flow import section as flow_section
from homeassistant.helpers import selector

from .const import DEFAULTS, DOMAIN
from .input_validation import mapping_report
from .models import ScheduleWindow, Settings, finite_number
from .readiness import control_readiness, schedule_summary


def number(low: float, high: float, step: float = 0.1):
    """Use explicit bounds and a numeric text input."""
    return selector.NumberSelector(
        selector.NumberSelectorConfig(
            min=low, max=high, step=step if step >= 0.001 else "any", mode="box"
        )
    )


def entity(domain: str):
    return selector.EntitySelector(selector.EntitySelectorConfig(domain=domain))


def validate_config(data: dict[str, Any]) -> dict[str, Any]:
    """Validate complete configuration, including manually edited entries."""
    normalized = {**DEFAULTS, **data}
    if not isinstance(normalized["name"], str) or not normalized["name"].strip():
        raise ValueError("Name must not be empty")
    if normalized["control_mode"] not in ("advice", "autonomous") or not isinstance(
        normalized["autonomous_confirmed"], bool
    ):
        raise ValueError("Invalid run level")
    if (
        normalized["control_mode"] == "autonomous"
        and normalized["autonomous_confirmed"] is not True
    ):
        raise ValueError("Acknowledge autonomous mode changes")
    settings = Settings.from_mapping(normalized)
    # Round-trip model validation is also used during integration setup.
    normalized.update(settings.to_mapping())
    if normalized["price_source"] not in ("home_assistant", "energyzero"):
        raise ValueError("Invalid price source")
    if normalized["price_source"] == "home_assistant":
        if not _is_sensor(normalized.get("electricity_price_entity_id")):
            raise ValueError("Select an electricity price sensor")
        if settings.boiler and not _is_sensor(normalized.get("gas_price_entity_id")):
            raise ValueError("Select a gas price sensor")
        if normalized["prices_all_in_confirmed"] is not True:
            raise ValueError("Confirm price units and inclusion of taxes/fees")
    for key in ("electricity_price_factor", "gas_price_factor"):
        value = normalized[key]
        if (
            isinstance(value, bool)
            or not isinstance(value, (int, float))
            or not math.isfinite(value)
            or not 0 < value <= 1000
        ):
            raise ValueError("Price factors must be positive finite numbers")
    for key in (
        "electricity_price_attributes",
        "electricity_start_key",
        "electricity_end_key",
        "electricity_value_key",
        "electricity_fetched_at_attribute",
        "gas_fetched_at_attribute",
    ):
        value = normalized[key]
        if not isinstance(value, str) or (
            key in ("electricity_start_key", "electricity_value_key") and not value.strip()
        ):
            raise ValueError("Price mapping fields must be strings with a start and value key")
    names = normalized["electricity_price_attributes"]
    if names and not any(name.strip() for name in names.split(",")):
        raise ValueError("Select forecast attributes or leave the field empty for current prices")
    for key, low, high in (
        ("indoor_max_age_seconds", 30, 3600),
        ("min_dwell_seconds", 60, 7200),
        ("electricity_interval_minutes", 15, 60),
    ):
        value = normalized[key]
        if (
            isinstance(value, bool)
            or not isinstance(value, (int, float))
            or not math.isfinite(value)
            or not low <= value <= high
        ):
            raise ValueError("Invalid constraint")
    if normalized.get("indoor_temperature_entity_id") and not _is_sensor(
        normalized["indoor_temperature_entity_id"]
    ):
        raise ValueError("Select a temperature sensor")
    inside = normalized["inside_temperature"]
    if (
        isinstance(inside, bool)
        or not isinstance(inside, (int, float))
        or not math.isfinite(inside)
        or not 0 <= inside <= 40
    ):
        raise ValueError("Invalid advisory indoor temperature")
    return normalized


def _is_sensor(entity_id: Any) -> bool:
    return isinstance(entity_id, str) and re.fullmatch(r"sensor\.[a-z0-9_]+", entity_id) is not None


def schema(section: str, values: dict[str, Any]) -> vol.Schema:
    """Keep forms grouped by the decision the user is making."""
    defaults = {**DEFAULTS, **Settings().to_mapping(), **values}
    fields = {}

    def add(key, validator, optional=False):
        marker = vol.Optional if optional else vol.Required
        if optional and not defaults.get(key):
            fields[marker(key)] = validator
        else:
            fields[marker(key, default=defaults[key])] = validator

    if section == "user":
        add("name", str)
        add(
            "price_source",
            selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=["home_assistant", "energyzero"], translation_key="price_source"
                )
            ),
        )
    elif section == "prices":
        if defaults["price_source"] == "home_assistant":
            add("electricity_price_entity_id", entity("sensor"), True)
            add("gas_price_entity_id", entity("sensor"), True)
            for key in (
                "electricity_price_attributes",
                "electricity_start_key",
                "electricity_end_key",
                "electricity_value_key",
                "electricity_fetched_at_attribute",
                "gas_fetched_at_attribute",
            ):
                add(key, str)
            add("electricity_interval_minutes", number(15, 60, 15))
            add("electricity_price_factor", number(0.0001, 100, 0.0001))
            add("gas_price_factor", number(0.0001, 100, 0.0001))
            add("prices_all_in_confirmed", bool)
        add("electricity_surcharge", number(-2, 5, 0.0001))
        add("gas_surcharge", number(-5, 5, 0.0001))
        add("max_data_age_minutes", number(15, 240, 1))
        add("max_gas_carry_hours", number(0, 48, 1))
    elif section == "room":
        for key, low, high, step in (
            ("latitude", -90, 90, 0.0001),
            ("longitude", -180, 180, 0.0001),
            ("room_area_m2", 1, 1000, 1),
            ("heat_loss_w_m2", 1, 300, 1),
            ("inside_temperature", 0, 40, 0.1),
            ("target_temperature", 5, 30, 0.1),
            ("setback_temperature", 5, 30, 0.1),
            ("min_temperature", 5, 30, 0.1),
            ("max_temperature", 5, 30, 0.1),
        ):
            add(key, number(low, high, step))
        add("indoor_temperature_entity_id", entity("sensor"), True)
        add("indoor_max_age_seconds", number(30, 3600, 1))
    elif section == "control":
        add(
            "control_mode",
            selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=["advice", "autonomous"], mode="list", translation_key="control_mode"
                )
            ),
        )
        add("autonomous_confirmed", bool)
    elif section == "sources":
        add("heat_pump_enabled", bool)
        add("heat_pump_name", str)
        add("heat_pump_model", str, True)
        add("heat_pump_entity_id", entity("climate"), True)
        add("heat_pump_capacity_kw", number(0.1, 50, 0.1))
        add("cop_correction", number(20, 200, 1))
        add("boiler_enabled", bool)
        add("boiler_name", str)
        add("boiler_model", str, True)
        add("boiler_entity_id", entity("climate"), True)
        add("boiler_efficiency", number(0.1, 1.0, 0.01))
        add("gas_energy_kwh_m3", number(1, 20, 0.01))
        add("min_dwell_seconds", number(60, 7200, 1))
    return vol.Schema(fields)


UI_GROUPS = {
    "sources": {
        "heat_pump_profile": [
            "heat_pump_name",
            "heat_pump_model",
            "heat_pump_capacity_kw",
            "cop_correction",
        ],
        "gas_profile": ["boiler_name", "boiler_model", "boiler_efficiency", "gas_energy_kwh_m3"],
        "switching": ["min_dwell_seconds"],
    },
    "room": {
        "safety": ["min_temperature", "max_temperature", "indoor_max_age_seconds"],
        "room_estimate": [
            "latitude",
            "longitude",
            "room_area_m2",
            "heat_loss_w_m2",
            "inside_temperature",
        ],
    },
    "prices": {
        "forecast_format": [
            "electricity_price_attributes",
            "electricity_start_key",
            "electricity_end_key",
            "electricity_value_key",
            "electricity_interval_minutes",
            "electricity_price_factor",
            "gas_price_factor",
            "electricity_fetched_at_attribute",
            "gas_fetched_at_attribute",
        ],
        "tariff_details": [
            "electricity_surcharge",
            "gas_surcharge",
            "max_data_age_minutes",
            "max_gas_carry_hours",
        ],
    },
}


def flat_input(values):
    result = dict(values)
    for groups in UI_GROUPS.values():
        for name in groups:
            if name in result:
                result.update(result.pop(name))
    return result


def ui_schema(name, values):
    fields = dict(schema(name, values).schema)
    for group, names in UI_GROUPS.get(name, {}).items():
        selected = {key: fields.pop(key) for key in list(fields) if str(key.schema) in names}
        if selected:
            fields[vol.Required(group, default={})] = flow_section(
                vol.Schema(selected), {"collapsed": True}
            )
    return vol.Schema(fields)


WEEKDAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")


class MappingReadinessFlowMixin:
    """Display live, read-only checks before saving, without selecting suggestions."""

    async def async_step_test_mapping(self, user_input=None):
        data = getattr(self, "_review_data", None) or validate_config(self._schedule_context())
        now = datetime.now(UTC)
        report = mapping_report(self.hass, data, now)
        if user_input is not None:
            action = user_input.get("action")
            if action == "edit_prices":
                self._pending_update(data)
                return await self.async_step_prices()
            if action == "continue" and report["ok"]:
                self._review_data = data
                if getattr(self, "_mapping_next", "readiness") == "schedule":
                    return await self.async_step_schedule()
                return await self.async_step_control_readiness()
            if action == "back" and getattr(self, "_read_only_check", False):
                self._review_data = None
                self._read_only_check = False
                return await self.async_step_init()
        lines = []
        if "entity_id" in report:
            lines += [
                f"Entity: {report['entity_id']}",
                f"Value: {report.get('value')} · unit: {report.get('unit')}",
                f"HA report: {report.get('last_reported', 'unknown')}",
                f"Data fetched: {report.get('fetched_at', 'unknown')} · basis: {report.get('freshness_basis', 'unknown')}",
                f"Data age: {report.get('age_seconds', 'unknown')} seconds · HA report age: {report.get('report_age_seconds', 'unknown')} seconds",
                f"Forecast fields: {', '.join(report.get('fields', [])) or 'none'}",
                f"Usable contiguous hours: {report['coverage']['hours']} · {report['coverage']['status']}",
            ]
        if "gas" in report:
            gas = report["gas"]
            lines.append(
                f"Gas: {gas['value']} {gas['unit']} · fetched {gas['fetched_at']} · HA report {gas['last_reported']} · age {gas['age_seconds']:.0f} seconds · basis {gas['freshness_basis']}"
            )
        lines += report["issues"] + report["warnings"]
        for candidate in report.get("suggestions", []):
            lines.append(
                f"Parsed suggestion (not selected): {candidate['entity_id']} · {candidate['coverage_hours']} usable hours; attributes {candidate['attributes']}; fields {candidate['start_key']}/{candidate['end_key']}/{candidate['value_key']}. Edit the mapping to choose it."
            )
        actions = ["retry", "edit_prices"]
        if report["ok"]:
            actions.append("continue")
        if getattr(self, "_read_only_check", False):
            actions.append("back")
        return self.async_show_form(
            step_id="test_mapping",
            data_schema=vol.Schema(
                {
                    vol.Required(
                        "action", default="continue" if report["ok"] else "edit_prices"
                    ): selector.SelectSelector(
                        selector.SelectSelectorConfig(
                            options=actions, translation_key="mapping_action"
                        )
                    )
                }
            ),
            description_placeholders={"results": "\n\n".join(lines)},
            errors={},
        )

    async def async_step_control(self, user_input=None):
        data = getattr(self, "_review_data", None) or self._schedule_context()
        errors = {}
        if user_input is not None:
            data = {**data, **user_input}
            try:
                data = validate_config(data)
            except ValueError, TypeError, KeyError:
                errors["base"] = "autonomous_confirmation_required"
            else:
                self._read_only_check = False
                self._review_data = data
                self._pending_update(data)
                self._mapping_next = "readiness"
                return await self.async_step_test_mapping()
        return self.async_show_form(
            step_id="control", data_schema=schema("control", data), errors=errors
        )

    def _pending_update(self, data):
        if hasattr(self, "_data"):
            self._data.update(data)
        else:
            self._pending.update(data)

    async def async_step_control_readiness(self, user_input=None):
        data = getattr(self, "_review_data", None) or validate_config(self._schedule_context())
        now = datetime.now(UTC)
        report = mapping_report(self.hass, data, now)
        ready = control_readiness(
            self.hass,
            data,
            now=now,
            prices_fresh=report["ok"] and report.get("coverage", {}).get("hours", 0) > 0,
        )
        if getattr(self, "_read_only_check", False):
            runtime = getattr(self.config_entry, "runtime_data", None)
            if runtime is not None:
                ready = runtime.readiness(now)
        if user_input is not None:
            if user_input.get("action") == "test_mapping":
                return await self.async_step_test_mapping()
            if getattr(self, "_read_only_check", False):
                self._read_only_check = False
                self._review_data = None
                return await self.async_step_init()
            if report["ok"] and (
                data.get("control_mode", "advice") == "advice"
                or ready["ready"]
                or user_input.get("save_advisory") is True
            ):
                return self.async_create_entry(title=self._schedule_entry_title(data), data=data)
        advice = data.get("control_mode", "advice") == "advice"
        results = [
            "**Advice only — heating control is off.** You can save and view the plan."
            if advice
            else "**Local controls are ready.** Fresh price/weather coverage will be checked again before enabling control."
            if ready["ready"]
            else "**Control blocked; advisory mode remains available.**"
        ]
        problems = [
            problem["message"]
            for problem in ready["issues"]
            if not advice or problem["code"] != "autonomous_not_configured"
        ]
        if problems:
            results += [
                "**Before autonomous heating can run:**",
                "\n".join(f"- {p}" for p in problems),
            ]
        if ready["warnings"]:
            results += ["**Things to check:**", "\n".join(f"- {w}" for w in ready["warnings"])]
        if not report["ok"]:
            results += report["issues"] + [
                "Return to Test mapping and edit the price mapping before saving."
            ]
        fields = {
            vol.Required("action", default="finish"): selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=["finish", "test_mapping"], translation_key="readiness_action"
                )
            ),
        }
        if not advice and not ready["ready"] and not getattr(self, "_read_only_check", False):
            fields[vol.Optional("save_advisory", default=False)] = bool
        return self.async_show_form(
            step_id="control_readiness",
            data_schema=vol.Schema(fields),
            description_placeholders={
                "results": "\n\n".join(results),
                "schedule": ready["schedule_summary"],
            },
            errors={},
        )


class ScheduleFlowMixin(MappingReadinessFlowMixin):
    """Edit a copied weekly schedule with selectors, saving only on Finish."""

    def _schedule_context(self):
        raise NotImplementedError

    def _ensure_schedule(self):
        if getattr(self, "_schedule_windows", None) is None:
            self._schedule_windows = deepcopy(self._schedule_context().get("schedule", []))
        return self._schedule_windows

    def _window_label(self, index):
        window = self._ensure_schedule()[index]
        days = ", ".join(WEEKDAYS[day][:3] for day in window["days"])
        return f"{days} · {window['start']}–{window['end']} · {window['temperature']:g} °C"

    async def async_step_schedule(self, user_input=None):
        windows = self._ensure_schedule()
        choices = ["add_window"]
        if windows:
            choices.extend(("edit_window", "remove_window"))
        choices.append("finish")
        return self.async_show_menu(
            step_id="schedule",
            menu_options=choices,
            description_placeholders={
                "schedule_preview": schedule_summary(
                    Settings.from_mapping({**self._schedule_context(), "schedule": windows})
                ),
                "windows": "\n".join(self._window_label(index) for index in range(len(windows)))
                or "No windows: use the configured target continuously.",
            },
        )

    async def async_step_add_window(self, user_input=None):
        self._ensure_schedule()
        self._editing_window = None
        return await self.async_step_window(user_input)

    def _choose_window_schema(self):
        return vol.Schema(
            {
                vol.Required("window"): selector.SelectSelector(
                    selector.SelectSelectorConfig(
                        options=[
                            {"value": str(index), "label": self._window_label(index)}
                            for index in range(len(self._ensure_schedule()))
                        ],
                    )
                ),
            }
        )

    def _window_index(self, value):
        if not isinstance(value, str) or not value.isdigit():
            raise ValueError("Invalid window")
        index = int(value)
        if not 0 <= index < len(self._ensure_schedule()):
            raise ValueError("Invalid window")
        return index

    async def async_step_edit_window(self, user_input=None):
        if not self._ensure_schedule():
            return await self.async_step_schedule()
        errors = {}
        if user_input is not None:
            try:
                self._editing_window = self._window_index(user_input.get("window"))
            except ValueError:
                errors["base"] = "invalid_configuration"
            else:
                return await self.async_step_window()
        return self.async_show_form(
            step_id="edit_window", data_schema=self._choose_window_schema(), errors=errors
        )

    async def async_step_remove_window(self, user_input=None):
        if not self._ensure_schedule():
            return await self.async_step_schedule()
        errors = {}
        if user_input is not None:
            try:
                index = self._window_index(user_input.get("window"))
            except ValueError:
                errors["base"] = "invalid_configuration"
            else:
                self._schedule_windows.pop(index)
                return await self.async_step_schedule()
        return self.async_show_form(
            step_id="remove_window", data_schema=self._choose_window_schema(), errors=errors
        )

    @staticmethod
    def _minute_time(value):
        if not isinstance(value, str):
            raise ValueError("Select a time")
        parts = value.split(":")
        if len(parts) == 3 and parts[2] == "00":
            return ":".join(parts[:2])
        if len(parts) == 2:
            return value
        raise ValueError("Schedule times must use whole minutes")

    async def async_step_window(self, user_input=None):
        windows = self._ensure_schedule()
        index = getattr(self, "_editing_window", None)
        settings = Settings.from_mapping(self._schedule_context())
        values = (
            windows[index]
            if index is not None
            else {
                "days": [0, 1, 2, 3, 4],
                "start": "07:00",
                "end": "22:00",
                "temperature": settings.target_temperature,
            }
        )
        errors = {}
        if user_input is not None:
            values = {**values, **user_input}
            try:
                days = user_input["days"]
                if not isinstance(days, list) or any(isinstance(day, bool) for day in days):
                    raise ValueError("Select weekdays")
                window = ScheduleWindow(
                    tuple(int(day) for day in days),
                    self._minute_time(user_input["start"]),
                    self._minute_time(user_input["end"]),
                    finite_number(user_input["temperature"]),
                )
                candidate = deepcopy(windows)
                record = {
                    "days": list(window.days),
                    "start": window.start,
                    "end": window.end,
                    "temperature": window.temperature,
                }
                if index is None:
                    candidate.append(record)
                else:
                    candidate[index] = record
                Settings.from_mapping({**self._schedule_context(), "schedule": candidate})
            except ValueError, TypeError, KeyError:
                errors["base"] = "invalid_configuration"
            else:
                self._schedule_windows = candidate
                return await self.async_step_schedule()
        return self.async_show_form(
            step_id="window",
            data_schema=vol.Schema(
                {
                    vol.Required(
                        "days", default=[str(day) for day in values["days"]]
                    ): selector.SelectSelector(
                        selector.SelectSelectorConfig(
                            options=[str(day) for day in range(7)],
                            translation_key="weekdays",
                            multiple=True,
                        )
                    ),
                    vol.Required("start", default=values["start"]): selector.TimeSelector(),
                    vol.Required("end", default=values["end"]): selector.TimeSelector(),
                    vol.Required("temperature", default=values["temperature"]): number(
                        settings.setback_temperature, settings.max_temperature, 0.1
                    ),
                }
            ),
            errors=errors,
        )

    async def async_step_finish(self, user_input=None):
        try:
            data = validate_config(
                {**self._schedule_context(), "schedule": self._ensure_schedule()}
            )
        except ValueError, TypeError, KeyError:
            return self.async_show_form(
                step_id="finish",
                data_schema=vol.Schema({}),
                errors={"base": "invalid_configuration"},
            )
        self._read_only_check = False
        self._review_data = data
        self._mapping_next = "readiness"
        return await self.async_step_control()


class SmartHouseHeatingFlow(ScheduleFlowMixin, config_entries.ConfigFlow, domain=DOMAIN):
    """Create one independently configured room/zone."""

    VERSION = 1

    def __init__(self):
        self._data = {}

    @staticmethod
    @callback
    def async_get_options_flow(config_entry):
        return SmartHouseHeatingOptionsFlow()

    async def async_step_user(self, user_input=None):
        if not self._data:
            self._data = {
                "latitude": self.hass.config.latitude,
                "longitude": self.hass.config.longitude,
                "timezone": self.hass.config.time_zone,
            }
        return await self._step("user", "room", user_input)

    async def async_step_prices(self, user_input=None):
        return await self._step("prices", "schedule", user_input)

    async def async_step_room(self, user_input=None):
        return await self._step("room", "sources", user_input)

    async def async_step_sources(self, user_input=None):
        return await self._step("sources", "prices", user_input)

    def _schedule_context(self):
        return self._data

    def _schedule_entry_title(self, data):
        return data["name"]

    async def _step(self, section, following, user_input):
        errors = {}
        if user_input is not None:
            user_input = flat_input(user_input)
            self._data.update(user_input)
            try:
                if section == "user" and (
                    not isinstance(self._data.get("name"), str)
                    or not self._data["name"].strip()
                    or self._data.get("price_source") not in ("home_assistant", "energyzero")
                ):
                    raise ValueError("Invalid name or price source")
                if section == "prices":
                    # Source choices are known by this point. Report missing
                    # price mappings here, where the user can repair them.
                    self._data = validate_config(self._data)
                # Validate each form against model constraints as early as possible.
                Settings.from_mapping(self._data)
            except ValueError, TypeError, KeyError:
                errors["base"] = "invalid_configuration"
            else:
                if section == "prices":
                    self._review_data = self._data.copy()
                    self._mapping_next = "schedule"
                    return await self.async_step_test_mapping()
                return await getattr(self, f"async_step_{following}")()
        return self.async_show_form(
            step_id=section, data_schema=ui_schema(section, self._data), errors=errors
        )


class SmartHouseHeatingOptionsFlow(ScheduleFlowMixin, config_entries.OptionsFlowWithReload):
    """Changing any option reloads in advisory mode."""

    def __init__(self):
        self._pending = {}

    async def async_step_init(self, user_input=None):
        self._read_only_check = True
        self._review_data = None
        self._mapping_next = "readiness"
        return self.async_show_menu(
            step_id="init",
            menu_options=[
                "user",
                "prices",
                "room",
                "sources",
                "schedule",
                "control",
                "test_mapping",
                "control_readiness",
            ],
        )

    async def async_step_user(self, user_input=None):
        return await self._step("user", user_input)

    async def async_step_prices(self, user_input=None):
        return await self._step("prices", user_input)

    async def async_step_room(self, user_input=None):
        return await self._step("room", user_input)

    async def async_step_sources(self, user_input=None):
        return await self._step("sources", user_input)

    def _schedule_context(self):
        return {**self.config_entry.data, **self.config_entry.options, **self._pending}

    def _schedule_entry_title(self, data):
        return ""

    async def _step(self, section, user_input):
        values = {**self.config_entry.data, **self.config_entry.options, **self._pending}
        errors = {}
        if user_input is not None:
            user_input = flat_input(user_input)
            self._read_only_check = False
            if section == "user":
                if (
                    not isinstance(user_input.get("name"), str)
                    or not user_input["name"].strip()
                    or user_input.get("price_source") not in ("home_assistant", "energyzero")
                ):
                    return self.async_show_form(
                        step_id=section,
                        data_schema=ui_schema(section, {**values, **user_input}),
                        errors={"base": "invalid_configuration"},
                    )
                self._pending.update(user_input)
                return await self.async_step_prices()
            # Optional empty mappings omitted by the form must be removable.
            for key in {
                "room": ["indoor_temperature_entity_id"],
                "sources": ["heat_pump_entity_id", "boiler_entity_id"],
                "prices": ["electricity_price_entity_id", "gas_price_entity_id"],
            }.get(section, []):
                values.pop(key, None)
            try:
                candidate = {**values, **user_input}
                if section == "sources":
                    settings = Settings.from_mapping(candidate)
                    if candidate["price_source"] == "home_assistant" and (
                        not _is_sensor(candidate.get("electricity_price_entity_id"))
                        or settings.boiler
                        and not _is_sensor(candidate.get("gas_price_entity_id"))
                    ):
                        # A newly enabled source may need a price mapping.
                        # Keep its profile while showing the repairable form.
                        self._pending.update(candidate)
                        return await self.async_step_prices()
                values = validate_config(candidate)
            except ValueError, TypeError, KeyError:
                errors["base"] = "invalid_configuration"
            else:
                self._pending.update(values)
                self._review_data = values
                self._mapping_next = "readiness"
                return await self.async_step_test_mapping()
        return self.async_show_form(
            step_id=section, data_schema=ui_schema(section, values), errors=errors
        )
