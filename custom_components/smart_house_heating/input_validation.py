"""Inspect price entities without changing devices or guessing missing tariff data."""

import math
from collections.abc import Mapping
from datetime import UTC, timedelta
from zoneinfo import ZoneInfo

from .models import PricePoint, Settings, finite_number
from .planner import _gas_at, interval_average
from .providers import ProviderError, _timestamp, _validate_intervals, parse_entity_electricity


def data_timestamp(state, attribute="fetched_at"):
    """A declared source fetch timestamp is authoritative, even if malformed."""
    if attribute and attribute in state.attributes:
        return _timestamp(state.attributes[attribute]), attribute
    return state.last_reported, "last_reported (source fetch time unknown)"


def entity_gas_price(state, options, now):
    """Use published validity when supplied; never renew a cached tariff's fetch time."""
    value = finite_number(state.state if state else None)
    unit = check_unit(state, options["gas_price_factor"], gas=True)
    if unit:
        raise ValueError(unit[1])
    fetched, _ = data_timestamp(state, options.get("gas_fetched_at_attribute", "fetched_at"))
    if fetched > now + timedelta(minutes=5):
        raise ValueError("Gas price report timestamp is in the future")
    if "valid_from" in state.attributes or "valid_until" in state.attributes:
        start = _timestamp(state.attributes.get("valid_from"))
        end = _timestamp(state.attributes.get("valid_until"))
        if not start <= now < end:
            raise ValueError("Gas tariff's published validity does not cover the current time")
        return PricePoint(start, end, value * options["gas_price_factor"], allow_carry=False)
    start = fetched.replace(minute=0, second=0, microsecond=0)
    return PricePoint(start, start + timedelta(hours=1), value * options["gas_price_factor"])


def entity_gas_prices(state, options, now):
    """Append explicitly all-in future gas days, never raw market-price cache rows."""
    current = entity_gas_price(state, options, now)
    if "all_in_prices" not in state.attributes:
        return (current,)
    rows = state.attributes["all_in_prices"]
    if not isinstance(rows, (list, tuple)):
        raise ValueError("Gas all_in_prices must contain explicit start/end/price records")
    fetched, _ = data_timestamp(state, options.get("gas_fetched_at_attribute", "fetched_at"))
    points = [current]
    for row in rows:
        if not isinstance(row, Mapping):
            raise ValueError("Gas forecast records must be objects")
        record_fetched = _timestamp(row.get("fetched_at", fetched))
        if record_fetched > now + timedelta(minutes=5):
            raise ValueError("Gas forecast fetch timestamp is in the future")
        point = PricePoint(
            _timestamp(row.get("start")),
            _timestamp(row.get("end")),
            finite_number(row.get("price")) * options["gas_price_factor"],
            allow_carry=False,
        )
        if point.end <= current.start:
            continue
        if point.start == current.start and point.end == current.end:
            if not math.isclose(point.value, current.value, rel_tol=1e-9, abs_tol=0.0000051):
                raise ValueError("Gas forecast conflicts with the current all-in tariff")
            continue
        points.append(point)
    return _validate_intervals(points)


def unit_factor(state, gas=False):
    """Convert only explicit, supported currency/energy units."""
    raw = state.attributes.get("unit_of_measurement") if state else None
    unit = str(raw or "").replace("€", "EUR").replace(" ", "").replace("³", "3").lower()
    factors = (
        {"eur/m3": 1, "ct/m3": 0.01, "cents/m3": 0.01}
        if gas
        else {"eur/kwh": 1, "ct/kwh": 0.01, "cents/kwh": 0.01, "eur/mwh": 0.001}
    )
    if unit not in factors:
        raise ValueError(
            f"Unit {raw!r} is not supported. Choose a price sensor with an explicit currency/energy unit."
        )
    return factors[unit]


def check_unit(state, factor, gas=False):
    try:
        expected = unit_factor(state, gas)
    except ValueError as err:
        return "unit_unverified", str(err)
    if not math.isclose(factor, expected, rel_tol=1e-9):
        return (
            "unit_mismatch",
            f"Unit {state.attributes.get('unit_of_measurement')} requires conversion factor {expected:g}; configured factor is {factor:g}.",
        )
    return None


def detect_price_mapping(state):
    """Recognise explicit record formats; never invent ends across missing prices."""
    if state is None or state.state in ("unknown", "unavailable"):
        raise ValueError(
            "The electricity price sensor is unavailable. Try again when it has loaded."
        )
    factor = unit_factor(state)
    candidates = []
    for names in ("today,tomorrow", "raw_today,raw_tomorrow", "prices"):
        rows = (
            [row for name in names.split(",") for row in (state.attributes.get(name) or ())]
            if all(
                (
                    state.attributes.get(name) is None
                    or isinstance(state.attributes.get(name), (list, tuple))
                )
                for name in names.split(",")
            )
            else []
        )
        if not rows or not all(isinstance(row, Mapping) for row in rows):
            continue
        for start, end, value in (
            ("start", "end", "price"),
            ("start", "end", "value"),
            ("start_time", "end_time", "price"),
            ("start_time", "end_time", "value"),
            ("startsAt", "endsAt", "total"),
            ("from", "till", "price"),
        ):
            if not all(start in row and value in row for row in rows):
                continue
            try:
                if all(end in row for row in rows):
                    interval = 60  # Every record supplies its own authoritative end.
                else:
                    times = sorted(_timestamp(row[start]) for row in rows)
                    steps = {
                        (b - a).total_seconds() / 60 for a, b in zip(times, times[1:], strict=False)
                    }
                    interval = min(steps) if steps else 0
                    if interval not in (15, 30, 60) or any(
                        step <= 0 or step % interval for step in steps
                    ):
                        continue
                mapping = {
                    "electricity_price_attributes": names,
                    "electricity_start_key": start,
                    "electricity_end_key": end,
                    "electricity_value_key": value,
                    "electricity_interval_minutes": interval,
                    "electricity_price_factor": factor,
                }
                points = parse_entity_electricity(
                    state.attributes,
                    names,
                    start_key=start,
                    end_key=end,
                    value_key=value,
                    interval_minutes=interval,
                    factor=factor,
                )
                candidates.append((mapping, points))
            except ValueError, KeyError, TypeError:
                continue
    if not candidates:
        raise ValueError(
            "No supported price forecast was found. Choose a forecast sensor, or use Advanced → Custom price format. A current-price sensor alone cannot create a forward plan."
        )
    # Do not silently choose conflicting fields when a source exposes several series.
    candidates.sort(key=lambda item: len(item[1]), reverse=True)
    chosen, points = candidates[0]
    for _, other in candidates[1:]:
        for left in points:
            for right in other:
                if (
                    left.start < right.end
                    and right.start < left.end
                    and not math.isclose(left.value, right.value, abs_tol=1e-9)
                ):
                    raise ValueError(
                        "This sensor contains conflicting price series. Select the intended series in Advanced → Custom price format."
                    )
    return chosen


def resolve_price_options(hass, options):
    """Resolve selected entities on each refresh, including late startup availability."""
    if (
        options.get("price_format", "custom") != "automatic"
        or options["price_source"] != "home_assistant"
    ):
        return options
    resolved = {
        **options,
        **detect_price_mapping(hass.states.get(options.get("electricity_price_entity_id", ""))),
    }
    if Settings.from_mapping(options).boiler:
        resolved["gas_price_factor"] = unit_factor(
            hass.states.get(options.get("gas_price_entity_id", "")), gas=True
        )
    return resolved


def indoor_reading(hass, options):
    """Use a selected temperature sensor or a thermostat's measured room temperature."""
    state = hass.states.get(options.get("indoor_temperature_entity_id", ""))
    if state is None or state.state in ("unknown", "unavailable"):
        return None, None
    climate = state.domain == "climate"
    if state.attributes.get("temperature_unit" if climate else "unit_of_measurement") != "°C":
        return None, None
    try:
        value = finite_number(
            state.attributes.get("current_temperature") if climate else state.state
        )
    except ValueError:
        return None, None
    return value, state.last_reported


def entity_prices(state, options, now):
    """Parse only the selected fields. Current-state prices need source validity bounds."""
    if state is None or state.state in ("unavailable", "unknown"):
        raise ProviderError("Electricity price sensor is unavailable")
    names = [
        name.strip() for name in options["electricity_price_attributes"].split(",") if name.strip()
    ]
    if names:
        return parse_entity_electricity(
            state.attributes,
            names,
            start_key=options["electricity_start_key"],
            end_key=options["electricity_end_key"],
            value_key=options["electricity_value_key"],
            interval_minutes=options["electricity_interval_minutes"],
            factor=options["electricity_price_factor"],
        )
    # Never derive a whole-hour tariff from a sensor's report time or configured
    # interval. Tibber may report a quarter-hour current price in this entity.
    start = state.attributes.get("valid_from", state.attributes.get("start"))
    end = state.attributes.get("valid_to", state.attributes.get("end"))
    if start is None or end is None:
        raise ProviderError(
            "Current price has no explicit validity start/end; it cannot safely represent a whole hour. Select a forecast sensor."
        )
    point = PricePoint(
        _timestamp(start),
        _timestamp(end),
        finite_number(state.state) * options["electricity_price_factor"],
    )
    hour = now.astimezone(UTC).replace(minute=0, second=0, microsecond=0)
    left, right = max(point.start, hour), min(point.end, hour + timedelta(hours=1))
    if left >= right:
        raise ProviderError("Current price validity does not cover this hour")
    return (PricePoint(left, right, point.value),)


def coverage(points, now, timezone):
    """Distinguish a missing day tail from a hole inside already published data."""
    start = now.astimezone(UTC).replace(minute=0, second=0, microsecond=0)
    count = 0
    for index in range(24):
        left = start + timedelta(hours=index)
        if interval_average(points, left, left + timedelta(hours=1)) is None:
            break
        count += 1
    if count == 24:
        return {"hours": count, "status": "ready", "missing_at": None}
    missing = start + timedelta(hours=count)
    time_zone = ZoneInfo(timezone) if isinstance(timezone, str) else timezone
    local = missing.astimezone(time_zone)
    today = now.astimezone(time_zone).date()
    later = any(point.end > missing for point in points)
    status = "gap_today" if local.date() == today else "forecast_gap"
    if local.date() > today and local.hour == 0 and not later:
        status = "tomorrow_not_published"
    return {"hours": count, "status": status, "missing_at": missing.isoformat()}


def inspect_electricity(state, options, now, *, time_zone=None):
    report = {
        "entity_id": state.entity_id if state else options.get("electricity_price_entity_id"),
        "value": state.state if state else None,
        "unit": state.attributes.get("unit_of_measurement") if state else None,
        "fields": sorted(k for k, v in state.attributes.items() if isinstance(v, (list, tuple)))
        if state
        else [],
        "issues": [],
        "warnings": [],
        "coverage": {"hours": 0, "status": "missing_entity"},
        "ok": False,
    }
    if state is None or state.state in ("unknown", "unavailable"):
        report["issues"].append("The selected electricity sensor is unavailable.")
        return report
    report["last_reported"] = state.last_reported.isoformat()
    try:
        fetched, basis = data_timestamp(
            state, options.get("electricity_fetched_at_attribute", "fetched_at")
        )
        report.update(
            fetched_at=fetched.isoformat(),
            freshness_basis=basis,
            age_seconds=(now - fetched).total_seconds(),
            report_age_seconds=(now - state.last_reported).total_seconds(),
        )
        if not -300 <= report["age_seconds"] <= options["max_data_age_minutes"] * 60:
            report["issues"].append(
                "Price data is stale (or fetched_at is in the future), regardless of the entity's recent report."
            )
        if basis.startswith("last_reported"):
            report["warnings"].append(
                "Source fetch time is unknown; freshness falls back to HA last_reported, which cannot prove the tariff was fetched again."
            )
    except ValueError:
        report["issues"].append(
            "The source fetched_at value is invalid; a fresh HA report cannot replace it."
        )
    unit = check_unit(state, options["electricity_price_factor"])
    if unit:
        report["issues"].append(unit[1])
    names = [n.strip() for n in options["electricity_price_attributes"].split(",") if n.strip()]
    for name in names:
        if name not in state.attributes and "tomorrow" not in name.lower():
            report["issues"].append(
                f"This sensor provides the current electricity price, but has no `{name}` attribute."
            )
    try:
        points = entity_prices(state, options, now)
        report["coverage"] = coverage(
            points, now, time_zone if time_zone is not None else options["timezone"]
        )
        if not report["coverage"]["hours"]:
            report["issues"].append(
                "No complete current-hour price coverage. A 15-minute current price is not a whole-hour tariff."
            )
        elif report["coverage"]["status"] != "ready":
            report["warnings"].append(
                {
                    "tomorrow_not_published": "Tomorrow's prices are not published yet.",
                    "gap_today": "There is a gap in today's published prices.",
                    "forecast_gap": "There is a gap in the published future prices.",
                }[report["coverage"]["status"]]
            )
    except (ValueError, KeyError, TypeError) as err:
        report["issues"].append(str(err))
    report["ok"] = not report["issues"]
    return report


def _mapping_report(hass, options, now, *, suggestions=True, time_zone=None):
    """Test a configured mapping; suggestions are parsed and never selected automatically."""
    if options["price_source"] != "home_assistant":
        return {
            "ok": True,
            "issues": [],
            "warnings": [
                "EnergyZero prices are checked on each bounded public-provider refresh; no HA price sensor is mapped."
            ],
            "suggestions": [],
        }
    report = inspect_electricity(
        hass.states.get(options.get("electricity_price_entity_id", "")),
        options,
        now,
        time_zone=time_zone,
    )
    report["suggestions"] = []
    if suggestions and not report["ok"]:
        for state in hass.states.async_all("sensor"):
            if state.entity_id == report["entity_id"]:
                continue
            # Test a bounded set of explicit, familiar record schemas. Never
            # guess units, VAT, fees, or silently change the chosen mapping.
            for attributes in ("today,tomorrow", "prices", "raw_today,raw_tomorrow"):
                if not any(n in state.attributes for n in attributes.split(",")):
                    continue
                for start, end, value in (
                    ("start", "end", "price"),
                    ("start_time", "end_time", "price"),
                    ("startsAt", "endsAt", "total"),
                    ("start", "end", "value"),
                ):
                    candidate = {
                        **options,
                        "electricity_price_entity_id": state.entity_id,
                        "electricity_price_attributes": attributes,
                        "electricity_start_key": start,
                        "electricity_end_key": end,
                        "electricity_value_key": value,
                    }
                    tested = inspect_electricity(state, candidate, now, time_zone=time_zone)
                    if tested["ok"]:
                        report["suggestions"].append(
                            {
                                "entity_id": state.entity_id,
                                "attributes": attributes,
                                "start_key": start,
                                "end_key": end,
                                "value_key": value,
                                "coverage_hours": tested["coverage"]["hours"],
                            }
                        )
                        break
                if (
                    report["suggestions"]
                    and report["suggestions"][-1]["entity_id"] == state.entity_id
                ):
                    break
                if len(report["suggestions"]) >= 5:
                    break
            if len(report["suggestions"]) >= 5:
                break
    settings = Settings.from_mapping(options)
    if settings.boiler:
        gas = hass.states.get(options.get("gas_price_entity_id", ""))
        try:
            finite_number(gas.state if gas else None)
            unit = check_unit(gas, options["gas_price_factor"], gas=True)
            if unit:
                report["issues"].append("Gas: " + unit[1])
            fetched, basis = data_timestamp(
                gas, options.get("gas_fetched_at_attribute", "fetched_at")
            )
            report["gas"] = {
                "value": gas.state,
                "unit": gas.attributes.get("unit_of_measurement"),
                "fetched_at": fetched.isoformat(),
                "last_reported": gas.last_reported.isoformat(),
                "freshness_basis": basis,
                "age_seconds": (now - fetched).total_seconds(),
            }
            gas_points = entity_gas_prices(gas, options, now)
            point = next(
                (point for point in gas_points if point.start <= now < point.end), gas_points[0]
            )
            if not point.allow_carry:
                report["gas"].update(
                    validity_basis="published_interval",
                    valid_from=point.start.isoformat(),
                    valid_until=point.end.isoformat(),
                )
            if "all_in_prices" in gas.attributes:
                report["gas"]["coverage"] = coverage(
                    gas_points, now, time_zone if time_zone is not None else settings.timezone
                )
            hour = now.astimezone(UTC).replace(minute=0, second=0, microsecond=0)
            if (
                fetched > now + timedelta(minutes=5)
                or _gas_at(
                    gas_points, hour, hour + timedelta(hours=1), options["max_gas_carry_hours"]
                )[0]
                is None
            ):
                report["issues"].append("Gas tariff is stale or future-dated.")
        except ValueError, TypeError, AttributeError:
            report["issues"].append(
                "Gas price or its source fetch timestamp is missing or invalid."
            )
    report["warnings"].append(
        "You must still confirm your contract taxes, VAT and supplier fees; units do not prove all-in pricing."
    )
    report["ok"] = not report["issues"]
    return report


def mapping_report(hass, options, now, *, suggestions=True, time_zone=None):
    try:
        resolved = resolve_price_options(hass, options)
    except ValueError as err:
        report = {
            "ok": False,
            "issues": [str(err)],
            "warnings": [],
            "suggestions": [],
            "coverage": {"hours": 0, "status": "unrecognised_format"},
        }
        if suggestions:
            for state in hass.states.async_all("sensor"):
                if state.entity_id == options.get("electricity_price_entity_id"):
                    continue
                try:
                    detected = detect_price_mapping(state)
                    tested = inspect_electricity(
                        state, {**options, **detected}, now, time_zone=time_zone
                    )
                except ValueError:
                    continue
                if tested["ok"]:
                    report["suggestions"].append(
                        {
                            "entity_id": state.entity_id,
                            "coverage_hours": tested["coverage"]["hours"],
                            "attributes": detected["electricity_price_attributes"],
                            "start_key": detected["electricity_start_key"],
                            "end_key": detected["electricity_end_key"],
                            "value_key": detected["electricity_value_key"],
                        }
                    )
                    if len(report["suggestions"]) >= 5:
                        break
        return report
    report = _mapping_report(hass, resolved, now, suggestions=suggestions, time_zone=time_zone)
    if resolved is not options:
        report["detected_mapping"] = {
            key: resolved[key]
            for key in (
                "electricity_price_attributes",
                "electricity_start_key",
                "electricity_end_key",
                "electricity_value_key",
                "electricity_interval_minutes",
                "electricity_price_factor",
                "gas_price_factor",
            )
        }
    return report
