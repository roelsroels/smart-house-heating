"""Read-only safety predicates shared by readiness and the controller."""

import math
from datetime import datetime


def finite(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def issue(code, message, entity_id=None):
    return {"code": code, "message": message, "entity_id": entity_id}


def input_issues(
    *,
    now,
    prices_fresh,
    indoor_temperature,
    indoor_updated_at,
    min_temperature,
    max_temperature,
    max_indoor_age_seconds,
    allow_stale_indoor=False,
):
    problems = []
    if prices_fresh is not True:
        problems.append(
            issue("missing_or_stale_prices", "No fresh, covered current-hour plan is available.")
        )
    if (
        not finite(indoor_temperature)
        or not isinstance(indoor_updated_at, datetime)
        or indoor_updated_at.utcoffset() is None
    ):
        problems.append(
            issue(
                "missing_indoor_temperature",
                "A reported Celsius room temperature is required for control.",
            )
        )
    elif (now - indoor_updated_at).total_seconds() < -5 or (
        not allow_stale_indoor
        and (now - indoor_updated_at).total_seconds() > max_indoor_age_seconds
    ):
        problems.append(
            issue(
                "stale_indoor_temperature",
                f"Room temperature exceeds the {max_indoor_age_seconds:g}-second age limit (or has a future timestamp).",
            )
        )
    if finite(indoor_temperature) and not min_temperature <= indoor_temperature < max_temperature:
        problems.append(
            issue(
                "indoor_temperature_limit",
                f"Room temperature must be at least {min_temperature:g} °C and below {max_temperature:g} °C.",
            )
        )
    return problems


def climate_issues(snapshot, targets, minimum, maximum, entity_id, *, autonomous=False):
    """Validate all requested targets, without changing mode or temperature."""
    problems = []
    if snapshot is None or not snapshot.available:
        return [
            issue(
                "unsafe_entity",
                f"{entity_id} is unavailable or does not support a single temperature target.",
                entity_id,
            )
        ]
    if snapshot.temperature_unit != "°C":
        problems.append(
            issue("unsafe_entity", f"{entity_id} must expose Celsius temperatures.", entity_id)
        )
    if autonomous and not {"heat", "off"} <= set(snapshot.hvac_modes):
        problems.append(
            issue(
                "unsupported_modes",
                f"{entity_id} must report support for Heat and Off for autonomous control.",
                entity_id,
            )
        )
    if snapshot.hvac_mode not in (("heat", "off") if autonomous else ("heat",)):
        problems.append(
            issue(
                "unsafe_entity",
                f"{entity_id} is {snapshot.hvac_mode}; heat mode is required. Change it yourself if appropriate.",
                entity_id,
            )
        )
    if not all(finite(v) for v in (snapshot.min_temperature, snapshot.max_temperature)):
        return problems + [
            issue(
                "unsafe_entity",
                f"{entity_id} has missing or invalid temperature bounds/target.",
                entity_id,
            )
        ]
    if snapshot.hvac_mode != "off" and not finite(snapshot.target_temperature):
        return problems + [
            issue(
                "missing_target",
                f"{entity_id} must report its current target while heating.",
                entity_id,
            )
        ]
    if snapshot.hvac_mode != "off" and (
        not snapshot.min_temperature <= snapshot.target_temperature <= snapshot.max_temperature
        or not minimum <= snapshot.target_temperature <= maximum
    ):
        problems.append(
            issue(
                "entity_temperature_limits",
                f"{entity_id}'s existing target is outside the configured or device limits.",
                entity_id,
            )
        )
    for label, target in targets:
        if (
            not finite(target)
            or not minimum <= target <= maximum
            or not snapshot.min_temperature <= target <= snapshot.max_temperature
        ):
            problems.append(
                issue(
                    "entity_temperature_limits",
                    f"{entity_id}: {label} {target:g} °C conflicts with device range {snapshot.min_temperature:g}–{snapshot.max_temperature:g} °C or configured limits.",
                    entity_id,
                )
            )
        step = getattr(snapshot, "target_step", None)
        if step is not None and (
            not finite(step)
            or step <= 0
            or (finite(target) and abs(target / step - round(target / step)) > 1e-6)
        ):
            problems.append(
                issue(
                    "entity_temperature_step",
                    f"{entity_id}: {label} {target:g} °C is incompatible with its temperature step {step}.",
                    entity_id,
                )
            )
    return problems
