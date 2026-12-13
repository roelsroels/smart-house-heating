"""Validated, Home Assistant independent settings and forecast records."""

from __future__ import annotations

import math
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Literal
from zoneinfo import ZoneInfo


def finite_number(value: Any, name: str = "value") -> float:
    """Accept numeric strings from APIs, but never null, booleans or NaN."""
    if value is None or isinstance(value, bool):
        raise ValueError(f"{name} must be a finite number")
    try:
        result = float(value)
    except (TypeError, ValueError, OverflowError) as err:
        raise ValueError(f"{name} must be a finite number") from err
    if not math.isfinite(result):
        raise ValueError(f"{name} must be a finite number")
    return result


def _bounded(value: Any, name: str, minimum: float, maximum: float) -> None:
    number = finite_number(value, name)
    if not minimum <= number <= maximum:
        raise ValueError(f"{name} must be between {minimum} and {maximum}")


def _aware(value: datetime) -> None:
    if not isinstance(value, datetime) or value.utcoffset() is None:
        raise ValueError("timestamps must include a timezone")


@dataclass(frozen=True, slots=True)
class Source:
    """One logical heat source; device mapping is optional in advisory mode."""

    kind: Literal["hp", "gas"]
    name: str
    climate_entity_id: str | None = None
    capacity_kw: float = 4.5
    cop_correction: float = 100.0
    efficiency: float = 0.90
    model: str = ""

    def __post_init__(self) -> None:
        if (
            self.kind not in ("hp", "gas")
            or not isinstance(self.name, str)
            or not self.name.strip()
        ):
            raise ValueError("source needs a supported kind and a name")
        if not isinstance(self.model, str):
            raise ValueError("source model must be text")
        if self.climate_entity_id is not None and (
            not isinstance(self.climate_entity_id, str)
            or re.fullmatch(r"climate\.[a-z0-9_]+", self.climate_entity_id) is None
        ):
            raise ValueError("source mapping must be a climate entity")
        _bounded(self.capacity_kw, "capacity_kw", 0.1, 100)
        _bounded(self.cop_correction, "cop_correction", 10, 200)
        _bounded(self.efficiency, "efficiency", 0.1, 1.0)


def _minute(value: str) -> int:
    try:
        hour_text, minute_text = value.split(":")
        hour, minute = int(hour_text), int(minute_text)
    except (AttributeError, TypeError, ValueError) as err:
        raise ValueError("schedule times must use HH:MM") from err
    if len(value) != 5 or not (0 <= hour <= 23 and 0 <= minute <= 59):
        raise ValueError("schedule times must use HH:MM")
    return hour * 60 + minute


@dataclass(frozen=True, slots=True)
class ScheduleWindow:
    """A weekly local-time comfort window; overnight windows start on days."""

    days: tuple[int, ...]
    start: str
    end: str
    temperature: float

    def __post_init__(self) -> None:
        if (
            not self.days
            or len(set(self.days)) != len(self.days)
            or any(
                isinstance(day, bool) or not isinstance(day, int) or not 0 <= day <= 6
                for day in self.days
            )
        ):
            raise ValueError("schedule days must be unique weekdays 0 (Monday) to 6")
        if _minute(self.start) == _minute(self.end):
            raise ValueError("schedule window must have a non-zero duration")
        finite_number(self.temperature, "schedule temperature")

    def intervals(self) -> tuple[tuple[int, int], ...]:
        """Return canonical minute intervals, splitting the Sunday wrap."""
        start, end = _minute(self.start), _minute(self.end)
        if end <= start:
            end += 1440
        intervals = []
        for day in self.days:
            left, right = day * 1440 + start, day * 1440 + end
            if right > 10080:
                intervals.extend(((left, 10080), (0, right - 10080)))
            else:
                intervals.append((left, right))
        return tuple(intervals)


@dataclass(frozen=True, slots=True)
class Settings:
    # Descriptive examples from the website, not certified device performance.
    heat_pump: Source | None = field(
        default_factory=lambda: Source("hp", "Heat pump (Airco)", model="Mitsubishi SCM40ZS-W")
    )
    boiler: Source | None = field(
        default_factory=lambda: Source("gas", "Gas/CV heating", model="Intergas 28/24A")
    )
    latitude: float = 52.3676
    longitude: float = 4.9041
    room_area_m2: float = 60.0
    heat_loss_w_m2: float = 50.0
    gas_energy_kwh_m3: float = 9.77
    electricity_surcharge: float = 0.0
    gas_surcharge: float = 0.0
    target_temperature: float = 20.0
    setback_temperature: float = 16.0
    min_temperature: float = 12.0
    max_temperature: float = 24.0
    timezone: str = "Europe/Amsterdam"
    schedule: tuple[ScheduleWindow, ...] = ()
    max_data_age_minutes: float = 60.0
    max_gas_carry_hours: float = 36.0

    def __post_init__(self) -> None:
        if self.heat_pump is None and self.boiler is None:
            raise ValueError("enable at least one source")
        if self.heat_pump is not None and self.heat_pump.kind != "hp":
            raise ValueError("heat_pump must be an hp source")
        if self.boiler is not None and self.boiler.kind != "gas":
            raise ValueError("boiler must be a gas source")
        ids = [s.climate_entity_id for s in self.sources if s.climate_entity_id]
        if len(set(ids)) != len(ids):
            raise ValueError("each source must map to a different climate entity")
        for key, lower, upper in (
            ("latitude", -90, 90),
            ("longitude", -180, 180),
            ("room_area_m2", 1, 10000),
            ("heat_loss_w_m2", 1, 1000),
            ("gas_energy_kwh_m3", 1, 20),
            ("electricity_surcharge", -5, 5),
            ("gas_surcharge", -5, 5),
            ("min_temperature", 5, 30),
            ("max_temperature", 5, 30),
            ("target_temperature", 5, 30),
            ("setback_temperature", 5, 30),
            ("max_data_age_minutes", 5, 240),
            ("max_gas_carry_hours", 0, 48),
        ):
            _bounded(getattr(self, key), key, lower, upper)
        if (
            self.min_temperature >= self.max_temperature
            or not self.min_temperature
            <= self.setback_temperature
            <= self.target_temperature
            <= self.max_temperature
        ):
            raise ValueError("require minimum <= setback <= target <= maximum temperature")
        ZoneInfo(self.timezone)
        intervals = []
        for window in self.schedule:
            _bounded(
                window.temperature,
                "schedule temperature",
                self.setback_temperature,
                self.max_temperature,
            )
            intervals.extend(window.intervals())
        intervals.sort()
        if any(a[1] > b[0] for a, b in zip(intervals, intervals[1:], strict=False)):
            raise ValueError("weekly schedule windows must not overlap")

    @property
    def sources(self) -> tuple[Source, ...]:
        return tuple(source for source in (self.heat_pump, self.boiler) if source is not None)

    @classmethod
    def from_mapping(cls, data: Mapping[str, Any]) -> Settings:
        """Load the flat UI/options format; ignore integration-only keys."""
        defaults = cls()
        kwargs: dict[str, Any] = {}
        for key in (
            "latitude",
            "longitude",
            "room_area_m2",
            "heat_loss_w_m2",
            "gas_energy_kwh_m3",
            "electricity_surcharge",
            "gas_surcharge",
            "target_temperature",
            "setback_temperature",
            "min_temperature",
            "max_temperature",
            "max_data_age_minutes",
            "max_gas_carry_hours",
        ):
            kwargs[key] = finite_number(data.get(key, getattr(defaults, key)), key)
        kwargs["timezone"] = data.get("timezone", defaults.timezone)
        for prefix, kind, default_source in (
            ("heat_pump", "hp", defaults.heat_pump),
            ("boiler", "gas", defaults.boiler),
        ):
            enabled = data.get(f"{prefix}_enabled", True)
            if not isinstance(enabled, bool):
                raise ValueError(f"{prefix}_enabled must be a boolean")
            kwargs[prefix] = (
                Source(
                    kind=kind,
                    name=data.get(f"{prefix}_name", default_source.name),
                    climate_entity_id=data.get(f"{prefix}_entity_id", data.get(f"{prefix}_entity"))
                    or None,
                    capacity_kw=finite_number(data.get("heat_pump_capacity_kw", 4.5))
                    if kind == "hp"
                    else 4.5,
                    cop_correction=finite_number(data.get("cop_correction", 100))
                    if kind == "hp"
                    else 100,
                    efficiency=finite_number(data.get("boiler_efficiency", 0.90))
                    if kind == "gas"
                    else 0.90,
                    model=data.get(f"{prefix}_model", default_source.model),
                )
                if enabled
                else None
            )
        raw_schedule = data.get("schedule", [])
        if not isinstance(raw_schedule, (list, tuple)):
            raise ValueError("schedule must be a list of weekly windows")
        try:
            kwargs["schedule"] = tuple(
                ScheduleWindow(
                    tuple(item["days"]),
                    item["start"],
                    item["end"],
                    finite_number(item.get("temperature", item.get("target"))),
                )
                for item in raw_schedule
            )
        except (KeyError, TypeError, AttributeError) as err:
            raise ValueError("invalid weekly schedule window") from err
        return cls(**kwargs)

    def to_mapping(self) -> dict[str, Any]:
        data = {
            key: getattr(self, key)
            for key in self.__dataclass_fields__
            if key not in ("heat_pump", "boiler", "schedule")
        }
        for prefix, source in (("heat_pump", self.heat_pump), ("boiler", self.boiler)):
            data[f"{prefix}_enabled"] = source is not None
            if source:
                data[f"{prefix}_name"] = source.name
                data[f"{prefix}_model"] = source.model
                if source.climate_entity_id:
                    data[f"{prefix}_entity_id"] = source.climate_entity_id
        if self.heat_pump:
            data["heat_pump_capacity_kw"] = self.heat_pump.capacity_kw
            data["cop_correction"] = self.heat_pump.cop_correction
        if self.boiler:
            data["boiler_efficiency"] = self.boiler.efficiency
        data["schedule"] = [
            {"days": list(w.days), "start": w.start, "end": w.end, "temperature": w.temperature}
            for w in self.schedule
        ]
        return data


@dataclass(frozen=True, slots=True)
class PricePoint:
    start: datetime
    end: datetime
    value: float
    allow_carry: bool = True

    def __post_init__(self) -> None:
        _aware(self.start)
        _aware(self.end)
        if self.end <= self.start:
            raise ValueError("interval end must follow start")
        finite_number(self.value)


@dataclass(frozen=True, slots=True)
class WeatherPoint:
    start: datetime
    end: datetime
    value: float

    def __post_init__(self) -> None:
        _aware(self.start)
        _aware(self.end)
        if self.end <= self.start:
            raise ValueError("interval end must follow start")
        _bounded(self.value, "outside temperature", -80, 60)


@dataclass(frozen=True, slots=True)
class Forecast:
    electricity: tuple[PricePoint, ...]
    gas: tuple[PricePoint, ...]
    weather: tuple[WeatherPoint, ...]
    prices_fetched_at: datetime
    weather_fetched_at: datetime

    def __post_init__(self) -> None:
        _aware(self.prices_fetched_at)
        _aware(self.weather_fetched_at)
