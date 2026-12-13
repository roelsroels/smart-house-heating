"""Hourly cost comparison ported from slim-verwarmen's public calculator.

This compares heat sources, not a thermal storage model. It does not invent
prices, promise room temperatures, or preheat a room to exploit negative prices.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

from .models import Forecast, PricePoint, Settings, WeatherPoint, finite_number

HOUR = timedelta(hours=1)


def estimate_cop(outside: float, target: float, correction: float = 100) -> float:
    """Keep the website's air-to-air COP curve, interpolation and defrost factor."""
    points = ((-10, 2.15), (-7, 2.45), (-2, 3.05), (2, 3.65), (7, 4.55), (10, 5.05), (15, 5.35))
    cop = points[0][1]
    for (x0, y0), (x1, y1) in zip(points, points[1:], strict=False):
        if outside <= x1:
            cop = y0 + (outside - x0) / (x1 - x0) * (y1 - y0)
            break
        cop = y1
    if -1 < outside < 5:
        cop *= 0.92
    cop -= max(0, target - 20) * 0.08
    return min(5.4, max(1.8, cop * correction / 100))


def temperature_at(settings: Settings, at: datetime, *, time_zone=None) -> float:
    """Apply local wall-clock schedules consistently across both DST folds."""
    if not settings.schedule:
        return settings.target_temperature
    local = at.astimezone(time_zone if time_zone is not None else ZoneInfo(settings.timezone))
    minute = local.weekday() * 1440 + local.hour * 60 + local.minute
    for window in settings.schedule:
        if any(start <= minute < end for start, end in window.intervals()):
            return window.temperature
    return settings.setback_temperature


@dataclass(frozen=True, slots=True)
class Snapshot:
    strategy: str
    cop: float | None
    hp_heat_price: float | None
    gas_heat_price: float | None
    heat_demand_kw: float
    hp_hourly_cost: float | None
    gas_hourly_cost: float | None
    capacity_limited: bool


def compute_snapshot(
    settings: Settings,
    electricity: float | None,
    gas: float | None,
    outside: float,
    inside: float,
    target: float | None = None,
) -> Snapshot:
    """Preserve website cost equations and the boiler-on-cost-tie decision."""
    target = settings.target_temperature if target is None else finite_number(target)
    outside, inside = finite_number(outside), finite_number(inside)
    hp = settings.heat_pump
    boiler = settings.boiler
    cop = estimate_cop(outside, target, hp.cop_correction) if hp else None
    hp_price = finite_number(electricity) / cop if hp and cop else None
    gas_price = (
        finite_number(gas) / (settings.gas_energy_kwh_m3 * boiler.efficiency) if boiler else None
    )
    steady_demand = (
        settings.room_area_m2 * settings.heat_loss_w_m2 * max(0, target - outside) / 20 / 1000
    )
    warmup_demand = max(0, target - inside) * 0.55
    demand = min(7.5, max(0.3, steady_demand + warmup_demand))
    limited = hp is not None and demand > hp.capacity_kw
    hp_hourly = None
    if hp is not None and hp_price is not None:
        hp_hourly = (
            demand * hp_price
            if gas_price is None
            else (
                min(hp.capacity_kw, demand) * hp_price + max(0, demand - hp.capacity_kw) * gas_price
            )
        )
    gas_hourly = demand * gas_price if gas_price is not None else None
    if hp is None:
        strategy = "gas"
    elif boiler is None:
        strategy = "hp"
    elif hp_hourly < gas_hourly:
        strategy = "hybrid" if limited else "hp"
    else:
        strategy = "gas"
    return Snapshot(strategy, cop, hp_price, gas_price, demand, hp_hourly, gas_hourly, limited)


@dataclass(frozen=True, slots=True)
class PlanSlot:
    start: datetime
    end: datetime
    strategy: str
    target_temperature: float
    electricity_price: float | None
    gas_price: float | None
    outside_temperature: float
    cop: float | None
    hp_heat_price: float | None
    gas_heat_price: float | None
    heat_demand_kw: float
    hp_hourly_cost: float | None
    gas_hourly_cost: float | None
    gas_estimated: bool
    capacity_limited: bool


@dataclass(frozen=True, slots=True)
class Plan:
    slots: tuple[PlanSlot, ...]
    status: str
    generated_at: datetime


def interval_average(
    points: tuple[PricePoint, ...] | tuple[WeatherPoint, ...], start: datetime, end: datetime
) -> float | None:
    """Weighted average only when the entire interval has unique coverage."""
    cursor, total = start, 0.0
    for point in sorted(points, key=lambda p: p.start):
        if point.end <= start or point.start >= end:
            continue
        left, right = max(point.start, start), min(point.end, end)
        if left != cursor:  # Both gaps and duplicate/overlapping intervals fail.
            return None
        total += (right - left).total_seconds() * finite_number(point.value)
        cursor = right
    return total / (end - start).total_seconds() if cursor == end else None


def _gas_at(
    points: tuple[PricePoint, ...], start: datetime, end: datetime, max_age_hours: float
) -> tuple[float | None, bool]:
    direct = interval_average(points, start, end)
    if direct is not None:
        return direct, False
    # Do not backfill before the first published tariff or across a real gap.
    ordered = sorted(points, key=lambda point: point.start)
    if not ordered or start < ordered[-1].end:
        return None, False
    latest = ordered[-1]
    if not latest.allow_carry:
        return None, False
    if end > latest.start + timedelta(hours=max_age_hours):
        return None, False
    return finite_number(latest.value), True


def build_plan(
    settings: Settings,
    forecast: Forecast,
    now: datetime,
    inside_temperature: float,
    *,
    time_zone=None,
) -> Plan:
    """Return at most 24 contiguous covered hours, refreshing the current target.

    The first slot starts at the current UTC hour. Its schedule is evaluated at
    now, so a coordinator re-evaluation each minute respects HH:MM windows.
    Future hourly slots show the target at their start; the controller always
    acts only on the freshly recomputed current slot.
    """
    if now.utcoffset() is None:
        raise ValueError("now must include a timezone")
    now = now.astimezone(UTC)
    inside = finite_number(inside_temperature, "inside_temperature")
    if not -20 <= inside <= 60:
        return Plan((), "invalid_inside_temperature", now)
    max_age = timedelta(minutes=settings.max_data_age_minutes)
    if not timedelta(minutes=-5) <= now - forecast.prices_fetched_at <= max_age:
        return Plan((), "stale_prices", now)
    if not timedelta(minutes=-5) <= now - forecast.weather_fetched_at <= max_age:
        return Plan((), "stale_weather", now)
    start = now.replace(minute=0, second=0, microsecond=0)
    slots = []
    status = "ready"
    for index in range(24):
        slot_start = start + index * HOUR
        slot_end = slot_start + HOUR
        electricity = interval_average(forecast.electricity, slot_start, slot_end)
        gas, gas_estimated = _gas_at(
            forecast.gas, slot_start, slot_end, settings.max_gas_carry_hours
        )
        outside = interval_average(forecast.weather, slot_start, slot_end)
        if settings.heat_pump and electricity is None:
            status = "missing_electricity"
            break
        if settings.boiler and gas is None:
            status = "missing_gas"
            break
        if outside is None:
            status = "missing_weather"
            break
        electricity = (
            electricity + settings.electricity_surcharge if electricity is not None else None
        )
        gas = gas + settings.gas_surcharge if gas is not None else None
        target = temperature_at(settings, now if index == 0 else slot_start, time_zone=time_zone)
        result = compute_snapshot(settings, electricity, gas, outside, inside, target)
        slots.append(
            PlanSlot(
                slot_start,
                slot_end,
                result.strategy,
                target,
                electricity,
                gas,
                outside,
                result.cop,
                result.hp_heat_price,
                result.gas_heat_price,
                result.heat_demand_kw,
                result.hp_hourly_cost,
                result.gas_hourly_cost,
                gas_estimated,
                result.capacity_limited,
            )
        )
    return Plan(tuple(slots), status if not slots or len(slots) == 24 else f"limited_{status}", now)
