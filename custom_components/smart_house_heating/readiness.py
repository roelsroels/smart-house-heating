"""Explain control readiness and the entire local weekly schedule without actions."""

from collections.abc import Mapping
from datetime import timedelta

from homeassistant.components.automation import DATA_COMPONENT

from .checks import climate_issues, input_issues, issue
from .input_validation import indoor_reading
from .models import Settings


def weekly_schedule(settings):
    days = []
    for day in range(7):
        intervals = [
            (max(a - day * 1440, 0), min(b - day * 1440, 1440), window.temperature)
            for window in settings.schedule
            for a, b in window.intervals()
            if a < (day + 1) * 1440 and b > day * 1440
        ]
        intervals.sort()
        cursor, parts = 0, []
        for start, end, temperature in intervals:
            if cursor < start:
                parts.append((cursor, start, settings.setback_temperature))
            parts.append((start, end, temperature))
            cursor = end
        if cursor < 1440:
            parts.append(
                (
                    cursor,
                    1440,
                    settings.setback_temperature
                    if settings.schedule
                    else settings.target_temperature,
                )
            )
        # Merge adjacent windows with the same target.
        merged = []
        for start, end, temperature in parts:
            if merged and merged[-1][1] == start and merged[-1][2] == temperature:
                merged[-1] = (merged[-1][0], end, temperature)
            else:
                merged.append((start, end, temperature))
        days.append(merged)
    return days


def schedule_summary(settings):
    rows = weekly_schedule(settings)
    names = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
    groups = []
    start = 0
    while start < 7:
        end = start
        while end < 6 and rows[end + 1] == rows[start]:
            end += 1
        label = (
            "Every day"
            if start == 0 and end == 6
            else "Weekdays"
            if start == 0 and end == 4
            else "Weekend"
            if start == 5 and end == 6
            else names[start]
            if start == end
            else f"{names[start]}–{names[end]}"
        )

        def clock(minute):
            return f"{minute // 60:02}:{minute % 60:02}"

        groups.append(
            label
            + ": "
            + "; ".join(f"{temp:g} °C {clock(a)}–{clock(b)}" for a, b, temp in rows[start])
        )
        start = end + 1
    return "\n".join(groups)


def _off_actions(value, mapped):
    """Find explicit entity-targeted off actions in visible HA automation config.

    Templates, device/area targets and external controllers cannot be proven
    safe from this inspection. This is a warning, never a readiness guarantee.
    """
    if isinstance(value, list):
        return any(_off_actions(item, mapped) for item in value)
    if not isinstance(value, Mapping):
        return False
    service = value.get("action", value.get("service"))
    target = value.get("target", {})
    data = value.get("data", {})
    entities = (
        target.get("entity_id", value.get("entity_id", data.get("entity_id", [])))
        if isinstance(target, Mapping) and isinstance(data, Mapping)
        else []
    )
    entities = (
        [entities] if isinstance(entities, str) else entities if isinstance(entities, list) else []
    )
    off = (
        service in ("climate.turn_off", "homeassistant.turn_off")
        or service == "climate.set_hvac_mode"
        and isinstance(data, Mapping)
        and data.get("hvac_mode") == "off"
    )
    if off and any(entity_id in mapped for entity_id in entities if isinstance(entity_id, str)):
        return True
    return any(
        _off_actions(item, mapped) for item in value.values() if isinstance(item, (list, Mapping))
    )


def control_readiness(
    hass,
    options,
    *,
    now,
    prices_fresh,
    recovery_pending=False,
    settings=None,
    allow_stale_indoor=False,
):
    # Import lazily to reuse the adapter's exact snapshot parsing. Its read-only
    # constructor and snapshot method send no services, storage or device I/O.
    from .coordinator import HAClimateAdapter

    settings = settings or Settings.from_mapping(options)
    inside, updated = indoor_reading(hass, options)
    problems = input_issues(
        now=now,
        prices_fresh=prices_fresh,
        indoor_temperature=inside,
        indoor_updated_at=updated,
        min_temperature=settings.min_temperature,
        max_temperature=settings.max_temperature,
        max_indoor_age_seconds=options["indoor_max_age_seconds"],
        allow_stale_indoor=allow_stale_indoor,
    )
    autonomous = (
        options.get("control_mode") == "autonomous" and options.get("autonomous_confirmed") is True
    )
    if not autonomous:
        problems.append(
            issue(
                "autonomous_not_configured",
                "Choose Autonomous heating under Configure → Heating mode and acknowledge the on/off and temperature changes before enabling it.",
            )
        )
    targets = [("setback", settings.setback_temperature), ("comfort", settings.target_temperature)]
    targets += [
        (f"scheduled target {window.start}–{window.end}", window.temperature)
        for window in settings.schedule
    ]
    adapter = HAClimateAdapter(hass, None)
    snapshots = []
    mapped = set()
    for source in settings.sources:
        entity_id = source.climate_entity_id
        if not entity_id:
            problems.append(
                issue(
                    "invalid_mapping",
                    f"{source.name}: select its climate entity before enabling control.",
                )
            )
            continue
        mapped.add(entity_id)
        snapshot = adapter.snapshot_from_state(entity_id, hass.states.get(entity_id))
        found = climate_issues(
            snapshot,
            targets,
            settings.min_temperature,
            settings.max_temperature,
            entity_id,
            autonomous=True,
        )
        for problem in found:
            problem["message"] = source.name + ": " + problem["message"]
        problems.extend(found)
        snapshots.append(
            {
                "entity_id": entity_id,
                "name": source.name,
                "mode": snapshot.hvac_mode if snapshot else None,
                "minimum": snapshot.min_temperature if snapshot else None,
                "maximum": snapshot.max_temperature if snapshot else None,
                "step": snapshot.target_step if snapshot else None,
            }
        )
    if recovery_pending:
        problems.append(
            issue(
                "recovery_required",
                "Owned setpoint recovery must finish before control can be enabled.",
            )
        )
    warnings = []
    if allow_stale_indoor:
        warnings.append(
            "Room reading timed out: using the last-known cheapest source with thermostat limits; autonomous control remains enabled."
        )
    for device in snapshots:
        if device["step"] is None:
            warnings.append(
                f"{device['name']} does not report a temperature step. Home Assistant/device validation and state acknowledgements remain in effect."
            )
    if settings.boiler and settings.boiler.climate_entity_id:
        warnings.append(
            "Central Gas/CV thermostat scope: it may affect other rooms. Verify its heating zone before enabling control."
        )
    component = hass.data.get(DATA_COMPONENT)
    for automation in getattr(component, "entities", ()):
        if _off_actions(getattr(automation, "raw_config", {}), mapped):
            warnings.append(
                f"Existing automation {getattr(automation, 'entity_id', 'unknown')} can turn a mapped device off. Its changes will pause this controller."
            )
    warnings.append(
        "Automation inspection is limited to explicit entity targets in loaded HA automation configurations. Device/area targets, templates, scripts and external device schedules may also change modes."
    )
    expires = now + timedelta(seconds=60)
    if updated is not None and not allow_stale_indoor:
        expires = min(expires, updated + timedelta(seconds=options["indoor_max_age_seconds"]))
    return {
        "ready": not problems,
        "checked_at": now.isoformat(),
        "expires_at": expires.isoformat(),
        "issues": problems,
        "warnings": warnings,
        "devices": snapshots,
        "schedule_summary": schedule_summary(settings),
    }
