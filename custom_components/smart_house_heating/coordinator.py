"""Price acquisition, advisory planning, and independent safety supervision."""

import asyncio
import logging
import math
from collections import deque
from dataclasses import asdict, replace
from datetime import UTC, datetime, timedelta

from homeassistant.components import persistent_notification
from homeassistant.components.climate import ClimateEntityFeature
from homeassistant.const import ATTR_TEMPERATURE
from homeassistant.core import Context, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.event import async_track_state_change_event, async_track_time_interval
from homeassistant.helpers.start import async_at_started
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator

from .const import DOMAIN
from .controller import ClimateSnapshot, SafeController
from .ha_inputs import fetch_ha_weather
from .input_validation import (
    check_unit,
    data_timestamp,
    entity_prices,
    indoor_reading,
    resolve_price_options,
)
from .models import Forecast, PricePoint, Settings
from .planner import build_plan
from .providers import async_fetch_forecast, fetch_energyzero, fetch_weather
from .readiness import control_readiness

_LOGGER = logging.getLogger(__name__)


def finite(value):
    """Unknown, unavailable, null, booleans and nonfinite numbers are missing."""
    if isinstance(value, bool) or value is None:
        return None
    try:
        result = float(value)
    except ValueError, TypeError, OverflowError:
        return None
    return result if math.isfinite(result) else None


class HAClimateAdapter:
    """Expose supported Heat/Off modes and bounded targets through HA services."""

    def __init__(self, hass, store):
        self.hass = hass
        self.store = store
        self.context = None
        self._command_contexts = deque(maxlen=32)

    async def read(self, entity_id):
        return self.snapshot_from_state(entity_id, self.hass.states.get(entity_id))

    def snapshot_from_state(self, entity_id, state):
        """Use the event's state so transient manual changes cannot disappear."""
        if state is None:
            return None
        attributes = state.attributes
        features = finite(attributes.get("supported_features", 0))
        supported = features is not None and features >= 0 and features.is_integer()
        return ClimateSnapshot(
            entity_id=entity_id,
            hvac_mode=state.state,
            command_owned=self.own_event(state),
            hvac_modes=tuple(v for v in attributes.get("hvac_modes", ()) if isinstance(v, str))
            if isinstance(attributes.get("hvac_modes", ()), (list, tuple))
            else (),
            target_temperature=finite(attributes.get(ATTR_TEMPERATURE)),
            temperature_unit=attributes.get("temperature_unit"),
            min_temperature=finite(attributes.get("min_temp")),
            max_temperature=finite(attributes.get("max_temp")),
            target_step=finite(attributes["target_temp_step"])
            if "target_temp_step" in attributes
            and finite(attributes["target_temp_step"]) is not None
            else 0
            if "target_temp_step" in attributes
            else None,
            available=state.state not in ("unknown", "unavailable")
            and supported
            and bool(int(features) & ClimateEntityFeature.TARGET_TEMPERATURE),
        )

    async def write(self, entity_id, target):
        snapshot = await self.read(entity_id)
        if (
            not SafeController._snapshot_usable(snapshot, entity_id)
            or not snapshot.min_temperature <= target <= snapshot.max_temperature
        ):
            raise ValueError("Thermostat cannot safely accept a Celsius heat target")
        # Reject targets the device would silently round. Users can select
        # compatible comfort/setback/schedule values without hidden adjustments.
        step = snapshot.target_step
        if "target_temp_step" in self.hass.states.get(entity_id).attributes and (
            step is None or step <= 0 or abs(target / step - round(target / step)) > 1e-6
        ):
            raise ValueError(
                "Thermostat temperature step is unknown or incompatible with the target"
            )
        context = (
            Context(user_id=self.context.user_id, parent_id=self.context.id)
            if self.context
            else Context()
        )
        self._command_contexts.append(context.id)
        async with asyncio.timeout(15):
            await self.hass.services.async_call(
                "climate",
                "set_temperature",
                {"entity_id": entity_id, "temperature": target},
                blocking=True,
                context=context,
            )

    def own_event(self, state):
        return state is not None and state.context.id in self._command_contexts

    async def write_state(self, entity_id, mode, target):
        snapshot = await self.read(entity_id)
        if (
            snapshot is None
            or not snapshot.available
            or snapshot.hvac_mode not in ("heat", "off")
            or mode == "heat"
            and not SafeController._snapshot_usable(snapshot, entity_id, allow_off=True)
            or mode not in snapshot.hvac_modes
            or mode not in ("heat", "off")
        ):
            raise ValueError("Thermostat cannot accept this operating mode")
        if mode == "heat":
            if target is None or not snapshot.min_temperature <= target <= snapshot.max_temperature:
                raise ValueError("Target is outside device limits")
            step = snapshot.target_step
            if "target_temp_step" in self.hass.states.get(entity_id).attributes and (
                step is None or step <= 0 or abs(target / step - round(target / step)) > 1e-6
            ):
                raise ValueError("Target does not match the device step")
            service, data = (
                "set_temperature",
                {"entity_id": entity_id, "hvac_mode": "heat", "temperature": target},
            )
        else:
            service, data = "set_hvac_mode", {"entity_id": entity_id, "hvac_mode": "off"}
        context = (
            Context(user_id=self.context.user_id, parent_id=self.context.id)
            if self.context
            else Context()
        )
        self._command_contexts.append(context.id)
        async with asyncio.timeout(15):
            await self.hass.services.async_call(
                "climate", service, data, blocking=True, context=context
            )

    async def save_journal(self, journal):
        await self.store.async_save(journal)


class HeatingCoordinator(DataUpdateCoordinator):
    """Poll clouds every 15 minutes; supervise control every minute and on state changes."""

    def __init__(self, hass, entry, options, *, time_zones):
        super().__init__(
            hass, _LOGGER, name=DOMAIN, config_entry=entry, update_interval=timedelta(minutes=15)
        )
        self.entry = entry
        self.options = options
        self._default_time_zone, self.time_zone = time_zones
        self.settings = Settings.from_mapping(options)
        self.session = async_get_clientsession(hass)
        self.store = Store(hass, 1, f"{DOMAIN}.{entry.entry_id}.ownership")
        self.adapter = HAClimateAdapter(hass, self.store)
        self.controller = None
        self.forecast = Forecast(
            (), (), (), datetime.min.replace(tzinfo=UTC), datetime.min.replace(tzinfo=UTC)
        )
        self.plan = None
        self.planning_inputs = None
        self.last_error = None
        self._unsubscribers = []
        self._tick_lock = asyncio.Lock()
        self._closing = False
        self._provider_failures = 0
        self._provider_error = None
        self._last_cheapest = None
        self.last_advice = None
        self.last_advice_inputs = None
        self.history = []
        self.history_store = Store(hass, 1, f"{DOMAIN}.{entry.entry_id}.history")
        self._test_entities = set()
        self._test_task = None

    async def async_initialize(self):
        journal = await self.store.async_load()
        history = await self.history_store.async_load()
        if isinstance(history, list):
            self.history = [item for item in history if isinstance(item, dict)][-3:]
        self.controller = SafeController(
            self.adapter,
            journal=journal,
            min_dwell_seconds=self.options["min_dwell_seconds"],
            autonomous=True,
        )
        await self.controller.async_recover()
        # Failed initial data retrieval still exposes a clear advisory status.
        await self.async_refresh()

    @callback
    def async_start(self):
        self._unsubscribers.append(
            async_track_time_interval(self.hass, self.async_tick, timedelta(minutes=1))
        )
        watched = self.mapped_entities + [
            self.options.get(key)
            for key in (
                "indoor_temperature_entity_id",
                "electricity_price_entity_id",
                "gas_price_entity_id",
                "weather_entity_id",
            )
        ]
        watched = [entity_id for entity_id in watched if entity_id]
        if watched:
            self._unsubscribers.append(
                async_track_state_change_event(self.hass, watched, self.async_state_changed)
            )
        # Inputs can become ready between the initial refresh and listener
        # attachment. Re-read them after HA finishes loading all integrations.
        self._unsubscribers.append(async_at_started(self.hass, self._async_started))

    async def _async_started(self, _hass):
        if self._closing:
            return
        await self.async_tick()
        if not self._closing and self._provider_failures:
            # A network/provider failure during early boot gets another chance
            # once HA is running. The coordinator coalesces refresh requests.
            await self.async_request_refresh()

    @property
    def mapped_entities(self):
        return [
            s.climate_entity_id
            for s in (self.settings.heat_pump, self.settings.boiler)
            if s and s.climate_entity_id
        ]

    def indoor(self):
        return indoor_reading(self.hass, self.options)

    def _local_forecast(self, now, weather, weather_fetched_at):
        options = resolve_price_options(self.hass, self.options)
        electricity = self.hass.states.get(options.get("electricity_price_entity_id", ""))
        if electricity is None or electricity.state in ("unknown", "unavailable"):
            raise ValueError("Electricity price sensor is unavailable")
        unit = check_unit(electricity, options["electricity_price_factor"])
        if unit:
            raise ValueError(unit[1])
        points = entity_prices(electricity, options, now)
        gas_points = ()
        updated, _ = data_timestamp(
            electricity, options.get("electricity_fetched_at_attribute", "fetched_at")
        )
        if updated > now + timedelta(minutes=5):
            raise ValueError("Electricity source fetch timestamp is in the future")
        if self.settings.boiler:
            try:
                gas_points = self._local_gas(now, options)
                if self.last_error == "invalid_gas_price":
                    self.last_error = self._provider_error
            except ValueError, TypeError, KeyError:
                self.last_error = "invalid_gas_price"
        return Forecast(tuple(points), gas_points, tuple(weather), updated, weather_fetched_at)

    def _local_gas(self, now, options):
        gas = self.hass.states.get(options.get("gas_price_entity_id", ""))
        value = finite(gas.state) if gas else None
        if value is None:
            raise ValueError("Gas price sensor is unavailable or not numeric")
        unit = check_unit(gas, options["gas_price_factor"], gas=True)
        if unit:
            raise ValueError(unit[1])
        gas_fetched, _ = data_timestamp(gas, options.get("gas_fetched_at_attribute", "fetched_at"))
        if gas_fetched > now + timedelta(minutes=5):
            raise ValueError("Gas price report timestamp is in the future")
        # Gas tariffs commonly update once daily. Their independent age
        # bound is max_gas_carry_hours, not electricity's polling interval.
        # Anchor to the actual report so a rebuild cannot extend validity.
        # The planner labels every hour after this first hour estimated.
        start = gas_fetched.replace(minute=0, second=0, microsecond=0)
        gas_points = (
            PricePoint(start, start + timedelta(hours=1), value * options["gas_price_factor"]),
        )
        return gas_points

    async def _async_update_data(self):
        if self._closing:
            return self.plan
        now = datetime.now(UTC)
        try:
            if self.options["price_source"] == "energyzero":
                if self.options.get("weather_entity_id"):
                    prices, (weather, weather_fetched) = await asyncio.gather(
                        fetch_energyzero(self.session, self.settings, now),
                        fetch_ha_weather(self.hass, self.options["weather_entity_id"]),
                    )
                    forecast = Forecast(prices[0], prices[1], tuple(weather), now, weather_fetched)
                else:
                    forecast = await async_fetch_forecast(self.session, self.settings, now)
                if (
                    not forecast.weather
                    or self.settings.heat_pump
                    and not forecast.electricity
                    or self.settings.boiler
                    and not forecast.gas
                ):
                    raise ValueError("Provider forecast has no data for an enabled source")
            else:
                if self.options.get("weather_entity_id"):
                    weather, weather_fetched = await fetch_ha_weather(
                        self.hass, self.options["weather_entity_id"]
                    )
                else:
                    weather = await fetch_weather(self.session, self.settings, now)
                    weather_fetched = now
                if not weather:
                    raise ValueError("Weather provider returned no forecast intervals")
                # Weather and mapped prices are independent inputs. Keep a
                # successful weather fetch even when price entities are still
                # unavailable; _rebuild reads those entities independently.
                forecast = replace(
                    self.forecast, weather=tuple(weather), weather_fetched_at=weather_fetched
                )
            if self._closing:
                return self.plan
            self.forecast = forecast
            self._provider_failures = 0
            self._provider_error = None
            self.update_interval = timedelta(minutes=15)
            self.last_error = None
        except (ValueError, TypeError, KeyError, TimeoutError, OSError, HomeAssistantError) as err:
            if self._closing:
                return self.plan
            self._provider_error = type(err).__name__
            self.last_error = self._provider_error
            self._provider_failures = min(self._provider_failures + 1, 5)
            self.update_interval = timedelta(
                seconds=min(30 * 2 ** (self._provider_failures - 1), 300)
            )
            _LOGGER.debug("Price/weather update failed: %s", err)
        if self._closing:
            return self.plan
        await self._rebuild(now)
        return self.plan

    async def _rebuild(self, now):
        if self.options["price_source"] == "home_assistant" and self.forecast:
            try:
                self.forecast = self._local_forecast(
                    now, self.forecast.weather, self.forecast.weather_fetched_at
                )
                if self.last_error == "invalid_local_prices":
                    self.last_error = self._provider_error
            except ValueError, TypeError, KeyError:
                self.forecast = replace(self.forecast, electricity=(), gas=())
                self.last_error = "invalid_local_prices"
        inside, reported_at = self.indoor()
        origin = "live"
        if inside is None:
            inside = self.options["inside_temperature"]
            reported_at = None
            origin = "input"
        elif reported_at is None or not (
            -5 <= (now - reported_at).total_seconds() <= self.options["indoor_max_age_seconds"]
        ):
            origin = "estimated"
        # Preserve the input used by this exact calculation. An entity can
        # report again before the frontend reads the resulting plan attributes.
        self.planning_inputs = {
            "inside_temperature": inside,
            "reported_at": reported_at,
            "origin": origin,
            "generated_at": now,
        }
        self.plan = build_plan(self.settings, self.forecast, now, inside, time_zone=self.time_zone)
        if self.plan.slots:
            self.last_advice = self.plan
            self.last_advice_inputs = dict(self.planning_inputs)
            record = asdict(self.plan.slots[0])
            record.update(start=record["start"].isoformat(), end=record["end"].isoformat())
            cutoff = (now - timedelta(hours=2)).replace(minute=0, second=0, microsecond=0)
            history = [
                item
                for item in self.history
                if isinstance(item.get("start"), str)
                and item["start"] != record["start"]
                and item["start"] >= cutoff.isoformat()
            ]
            history = sorted([*history, record], key=lambda item: item["start"])[-3:]
            if history != self.history:
                self.history = history
                try:
                    await self.history_store.async_save(history)
                except OSError:
                    _LOGGER.debug("Could not save advisory history")

    async def async_state_changed(self, event):
        if self._closing:
            return
        if (
            event.data["entity_id"] in self.mapped_entities
            or event.data["entity_id"] in self._test_entities
        ):
            entity_id = event.data["entity_id"]
            snapshot = self.adapter.snapshot_from_state(entity_id, event.data.get("new_state"))
            if snapshot is None:
                snapshot = ClimateSnapshot(entity_id, "unavailable", None, available=False)
            state = event.data.get("new_state")
            old = event.data.get("old_state")
            own = self.adapter.own_event(state)
            changed_control = bool(
                state
                and old
                and (
                    state.state != old.state
                    or state.attributes.get(ATTR_TEMPERATURE)
                    != old.attributes.get(ATTR_TEMPERATURE)
                )
            )
            manual = bool(
                changed_control and (state.context.user_id or state.context.parent_id) and not own
            )
            if self.controller.testing and manual:
                self.controller.test_manual_entities.add(entity_id)
            await self.controller.async_external_change(
                snapshot, now=datetime.now(UTC), own_command=own, manual_command=manual
            )
        await self.async_tick()

    async def async_tick(self, now=None):
        if self._closing:
            return
        async with self._tick_lock:
            if self._closing:
                return
            now = now or datetime.now(UTC)
            await self._rebuild(now)
            if not self.controller.armed:
                if self.controller.recovery_pending:
                    await self.controller.async_recover(now=now)
            else:
                await self._control(now)
            self._publish_plan()

    @callback
    def _publish_plan(self):
        """Publish local changes without postponing the provider refresh.

        DataUpdateCoordinator.async_set_updated_data resets its polling timer.
        Calling it on every minute/entity event would keep moving the remote
        refresh into the future, including the retries after a startup failure.
        """
        if not self._closing:
            self.data = self.plan
            self.async_update_listeners()

    def readiness(self, now=None):
        now = now or datetime.now(UTC)
        slot = self.plan.slots[0] if self.plan and self.plan.slots else None
        max_age = timedelta(minutes=self.settings.max_data_age_minutes)
        fresh = bool(
            slot
            and slot.start <= now < slot.end
            and timedelta(minutes=-5) <= now - self.forecast.prices_fetched_at <= max_age
            and timedelta(minutes=-5) <= now - self.forecast.weather_fetched_at <= max_age
        )
        report = control_readiness(
            self.hass,
            self.options,
            now=now,
            prices_fresh=fresh,
            settings=self.settings,
            recovery_pending=not self.controller.armed and self.controller.recovery_pending,
            allow_stale_indoor=self._temperature_fallback(now),
        )
        if self.controller.testing or self._test_task and not self._test_task.done():
            report["ready"] = False
            report["issues"].append(
                {
                    "code": "testing",
                    "entity_id": None,
                    "message": "Heating test is running; wait for its results and restoration before enabling control.",
                }
            )
        return report

    def _temperature_fallback(self, now):
        inside, updated = self.indoor()
        return bool(
            self.controller
            and self.controller.armed
            and self.options.get("temperature_timeout_action") == "keep_cheapest"
            and self._last_cheapest in self.mapped_entities
            and inside is not None
            and updated is not None
            and (now - updated).total_seconds() > self.options["indoor_max_age_seconds"]
        )

    async def _control(self, now):
        inside, updated = self.indoor()
        timed_out = (
            inside is None
            or updated is None
            or not -5 <= (now - updated).total_seconds() <= self.options["indoor_max_age_seconds"]
        )
        fallback = self._temperature_fallback(now)
        if timed_out and not fallback:
            await self.controller.async_stop_sources(
                self.mapped_entities, "temperature_timeout_off", now=now
            )
            return
        ready = self.readiness(now)
        if not ready["ready"]:
            if timed_out:
                await self.controller.async_stop_sources(
                    self.mapped_entities, "temperature_fallback_blocked", now=now
                )
            else:
                await self.controller.async_disarm(ready["issues"][0]["code"], now=now)
            return
        slot = self.plan.slots[0] if self.plan and self.plan.slots else None
        selected = []
        if slot:
            for kind, source in (("hp", self.settings.heat_pump), ("gas", self.settings.boiler)):
                if source and source.climate_entity_id and slot.strategy in (kind, "hybrid"):
                    selected.append(source.climate_entity_id)
        if fallback:
            selected = [self._last_cheapest]
        elif slot:
            candidates = [
                (slot.hp_heat_price, self.settings.heat_pump),
                (slot.gas_heat_price, self.settings.boiler),
            ]
            candidates = [
                (cost, source)
                for cost, source in candidates
                if cost is not None and source and source.climate_entity_id
            ]
            if candidates:
                self._last_cheapest = min(
                    candidates, key=lambda pair: (pair[0], pair[1].kind != "gas")
                )[1].climate_entity_id
        complete_mapping = all(
            s.climate_entity_id for s in (self.settings.heat_pump, self.settings.boiler) if s
        )
        inside, updated = self.indoor()
        await self.controller.async_cycle(
            now=now,
            mapped_entities=self.mapped_entities if complete_mapping else [],
            selected_entities=selected,
            target_temperature=slot.target_temperature
            if slot
            else self.settings.target_temperature,
            setback_temperature=self.settings.setback_temperature,
            min_temperature=self.settings.min_temperature,
            max_temperature=self.settings.max_temperature,
            prices_fresh=bool(slot and slot.start <= now < slot.end),
            indoor_temperature=inside,
            indoor_updated_at=updated,
            max_indoor_age_seconds=self.options["indoor_max_age_seconds"],
            allow_stale_indoor=fallback,
            ignore_dwell=fallback,
        )
        if fallback and self.controller.armed:
            self.controller.reason = "temperature_fallback"

    async def async_arm(self, context=None):
        if self._closing:
            return
        if self.controller.testing or self._test_task and not self._test_task.done():
            raise HomeAssistantError("Wait for the heating test and restoration to finish.")
        if (
            self.options.get("control_mode") != "autonomous"
            or self.options.get("autonomous_confirmed") is not True
        ):
            raise HomeAssistantError(
                "Choose Autonomous heating under Configure → Heating mode and acknowledge what it can change before enabling it."
            )
        # Rebuild from current states, then inspect every target without actions.
        async with self._tick_lock:
            await self._rebuild(datetime.now(UTC))
            ready = self.readiness()
            if not ready["ready"]:
                if self.controller.armed:
                    await self.controller.async_disarm(ready["issues"][0]["code"])
                else:
                    self.controller.reason = ready["issues"][0]["code"]
                self._publish_plan()
                return
        self.adapter.context = context
        was_armed = self.controller.armed
        await self.controller.async_arm()
        if self._closing:
            await self.controller.async_disarm("unloaded")
            return
        await self.async_tick()
        if self.controller.armed and not was_armed:
            persistent_notification.async_create(
                self.hass,
                f"Autonomous heating is enabled for {self.options['name']}. Smart house heating may start/stop mapped sources and change their targets to follow the plan. Manual changes pause control. Central Gas/CV heating can affect other rooms.",
                title="Smart house heating — autonomous control",
                notification_id=f"{DOMAIN}_{self.entry.entry_id}_autonomous",
            )

    async def async_test_controls(self, data, context=None):
        """Use submitted mappings, explicitly, while normal control stays paused."""
        from .config_flow import validate_config
        from .input_validation import mapping_report

        data = validate_config(data)
        settings = Settings.from_mapping(data)
        sources = settings.sources
        entities = [source.climate_entity_id for source in sources]
        report = mapping_report(self.hass, data, datetime.now(UTC), time_zone=self.time_zone)
        results = ["Input check: " + message for message in report["issues"]]
        inside, updated = indoor_reading(self.hass, data)
        results.append(
            "Room temperature: "
            + (
                f"{inside:g} °C read successfully."
                if inside is not None
                else "unavailable. Select a readable Celsius sensor or measured climate temperature."
            )
        )
        from .checks import input_issues

        room_issues = input_issues(
            now=datetime.now(UTC),
            prices_fresh=True,
            indoor_temperature=inside,
            indoor_updated_at=updated,
            min_temperature=settings.min_temperature,
            max_temperature=settings.max_temperature,
            max_indoor_age_seconds=data["indoor_max_age_seconds"],
        )
        if room_issues:
            return (
                results
                + [problem["message"] for problem in room_issues]
                + ["No heating commands sent. Fix the room measurement or limits and test again."]
            )
        if not entities or any(not eid for eid in entities):
            return results + [
                "Map a climate entity for every enabled source before testing heating commands. No commands sent."
            ]
        for entry in (
            self.hass.config_entries.async_entries(DOMAIN) if self.hass.config_entries else []
        ):
            if entry.entry_id != self.entry.entry_id:
                other = {**entry.data, **entry.options}
                if set(entities) & {
                    other.get("heat_pump_entity_id"),
                    other.get("boiler_entity_id"),
                }:
                    return results + [
                        "A test entity belongs to another Smart house heating zone. Use distinct mappings; no commands sent."
                    ]
        self._test_task = asyncio.current_task()
        self._test_entities = set(entities)
        previous_context = self.adapter.context
        self.adapter.context = context
        self._publish_plan()
        extra = self._test_entities - set(self.mapped_entities)
        unsub = (
            async_track_state_change_event(self.hass, list(extra), self.async_state_changed)
            if extra
            else lambda: None
        )
        try:
            async with self._tick_lock:
                if self._closing:
                    return ["Integration is unloading. No commands sent."]
                results += await self.controller.async_test_sources(
                    entities,
                    settings.target_temperature,
                    settings.min_temperature,
                    settings.max_temperature,
                )
        finally:
            unsub()
            self._test_entities.clear()
            self._test_task = None
            self.adapter.context = previous_context
            self._publish_plan()
        return results + [
            "State acknowledgements confirm HA control, not physical heat output. Check the actual devices if results disagree."
        ]

    async def async_pause(self):
        await self.controller.async_disarm()
        if not self._closing:
            self._publish_plan()

    async def async_close(self):
        self._closing = True
        if self._test_task and not self._test_task.done():
            self._test_task.cancel()
        for unsubscribe in self._unsubscribers:
            unsubscribe()
        self._unsubscribers.clear()
        async with self._tick_lock:
            if self.controller is not None:
                await self.controller.async_disarm("unloaded")
