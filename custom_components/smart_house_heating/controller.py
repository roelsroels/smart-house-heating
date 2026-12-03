"""Conservative, Home Assistant independent thermostat setpoint controller.

Autonomous mode owns heat/off modes and bounded temperature targets.
Arming is intentionally held in memory only.
The journal is written before a command so a restart can release owned targets.
"""

from __future__ import annotations

import asyncio
import math
import re
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from typing import Any, Protocol

from .checks import climate_issues, input_issues


@dataclass(frozen=True)
class ClimateSnapshot:
    """The current state of one explicitly mapped thermostat, in Celsius."""

    entity_id: str
    hvac_mode: str
    target_temperature: float | None
    temperature_unit: str = "°C"
    min_temperature: float = 5.0
    max_temperature: float = 35.0
    available: bool = True
    target_step: float | None = None
    hvac_modes: tuple[str, ...] = ()
    command_owned: bool = False


class ClimateAdapter(Protocol):
    """The only effects required by the pure controller."""

    async def read(self, entity_id: str) -> ClimateSnapshot | None:
        """Read a state without device I/O; return None if it does not exist."""

    async def write(self, entity_id: str, target_temperature: float) -> None:
        """Set only this climate entity's temperature; raise on failure."""

    async def write_state(self, entity_id: str, mode: str, target: float | None) -> None:
        """Set Heat with a bounded target, or Off; raise on failure."""

    async def save_journal(self, journal: dict[str, Any]) -> None:
        """Durably store the ownership journal, before returning."""


@dataclass
class _OwnedTarget:
    original: float | None
    last: float | None
    previous: float | None
    pending_until: datetime
    restoring: bool = False
    original_mode: str = "heat"
    last_mode: str = "heat"
    previous_mode: str = "heat"
    stop_only: bool = False
    hold_stop: bool = False


def _finite(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _same(first: float | None, second: float) -> bool:
    return _finite(first) and abs(float(first) - second) < 0.01


def _aware(value: Any) -> bool:
    return isinstance(value, datetime) and value.utcoffset() is not None


class SafeController:
    """Own bounded setpoints temporarily, always yielding to other controls.

    ``async_external_change`` should be called for changes of a mapped entity's
    HVAC mode or target. Temperature-report events alone are harmless. Expected
    transitions are allowed briefly because device acknowledgements can lag a
    completed service call. An unchanged target cannot reveal who changed it.
    """

    def __init__(
        self,
        adapter: ClimateAdapter,
        journal: dict[str, Any] | None = None,
        *,
        min_dwell_seconds: float = 900,
        acknowledgement_seconds: float = 30,
        autonomous: bool = False,
    ) -> None:
        self.adapter = adapter
        self.autonomous = autonomous
        self.armed = False
        self.testing = False
        self.test_manual_entities = set()
        self.reason = "advisory"
        self.last_error: str | None = None
        self._lock = asyncio.Lock()
        self._owned: dict[str, _OwnedTarget] = {}
        self._observed: dict[str, ClimateSnapshot] = {}
        self._selection: frozenset[str] | None = None
        self._last_switch: datetime | None = None
        if not _finite(min_dwell_seconds) or min_dwell_seconds < 0:
            raise ValueError("Invalid minimum dwell time")
        if not _finite(acknowledgement_seconds) or acknowledgement_seconds < 0:
            raise ValueError("Invalid acknowledgement time")
        self._dwell = timedelta(seconds=min_dwell_seconds)
        self._acknowledgement = timedelta(seconds=acknowledgement_seconds)
        if journal:
            self._load_journal(journal)

    @property
    def journal(self) -> dict[str, Any]:
        """Return JSON-serializable recovery data, never an armed flag."""
        mode_journal = self.autonomous or any(
            item.original_mode != "heat" or item.last_mode != "heat" or item.previous_mode != "heat"
            for item in self._owned.values()
        )
        return {
            "version": 2 if mode_journal else 1,
            "owned": {
                entity_id: {
                    "original": item.original,
                    "last": item.last,
                    "previous": item.previous,
                    "pending_until": item.pending_until.isoformat(),
                    "restoring": item.restoring,
                    **({"stop_only": True} if item.stop_only else {}),
                    **({"hold_stop": True} if item.hold_stop else {}),
                    **(
                        {
                            "original_mode": item.original_mode,
                            "last_mode": item.last_mode,
                            "previous_mode": item.previous_mode,
                        }
                        if mode_journal
                        else {}
                    ),
                }
                for entity_id, item in self._owned.items()
            },
        }

    @property
    def recovery_pending(self) -> bool:
        """Whether targets are still owned or need another recovery attempt."""
        return bool(self._owned)

    def _load_journal(self, journal: dict[str, Any]) -> None:
        """Reject corrupt data instead of treating arbitrary data as commands."""
        if journal.get("version") not in (1, 2) or not isinstance(journal.get("owned"), dict):
            raise ValueError("Unsupported or invalid controller journal")
        for entity_id, raw in journal["owned"].items():
            if not self._entity_id_valid(entity_id) or not isinstance(raw, dict):
                raise ValueError("Invalid journal entity")
            modes = [raw.get(f"{key}_mode", "heat") for key in ("original", "last", "previous")]
            for key, mode in zip(("original", "last", "previous"), modes, strict=True):
                if mode not in ("heat", "off") or not (
                    _finite(raw.get(key))
                    or mode == "off"
                    and raw.get(key) is None
                    or raw.get("stop_only") is True
                    and key == "previous"
                    and raw.get(key) is None
                ):
                    raise ValueError("Invalid journal temperature or mode")
            try:
                pending_until = datetime.fromisoformat(raw["pending_until"])
            except (KeyError, TypeError, ValueError) as err:
                raise ValueError("Invalid journal timestamp") from err
            if not _aware(pending_until):
                raise ValueError("Journal timestamps must include a timezone")
            if not isinstance(raw.get("restoring", False), bool):
                raise ValueError("Invalid journal recovery state")
            if not isinstance(raw.get("hold_stop", False), bool):
                raise ValueError("Invalid stop acknowledgement flag")
            if not isinstance(raw.get("stop_only", False), bool):
                raise ValueError("Invalid stop recovery flag")
            self._owned[entity_id] = _OwnedTarget(
                raw["original"],
                raw["last"],
                raw["previous"],
                pending_until,
                raw.get("restoring", False),
                *modes,
                raw.get("stop_only", False),
                raw.get("hold_stop", False),
            )
        if self._owned:
            self.reason = "restart_recovery"

    @staticmethod
    def _entity_id_valid(entity_id: Any) -> bool:
        return (
            isinstance(entity_id, str)
            and re.fullmatch(r"climate\.[a-z0-9_]+", entity_id) is not None
        )

    async def async_arm(self) -> bool:
        """Explicitly arm this session. The next cycle must pass every check."""
        async with self._lock:
            if self.armed:
                return True
            if self._owned and not self.armed:
                self.reason = "recovery_required"
                return False
            self.armed = True
            self.reason = "armed_waiting_for_validation"
            self.last_error = None
            self._selection = None
            self._last_switch = None
            self._observed.clear()
            return True

    async def async_recover(self, *, now: datetime | None = None) -> None:
        """Release journaled setpoints after restart; never rearm control."""
        async with self._lock:
            self.armed = False
            self.reason = "restart_recovery"
            await self._restore(now or datetime.now(UTC))

    async def async_disarm(
        self, reason: str = "manual_pause", *, now: datetime | None = None
    ) -> None:
        """Stop optimization and restore targets still provably owned by us."""
        async with self._lock:
            await self._disarm(reason, now or datetime.now(UTC))

    async def _disarm(self, reason: str, now: datetime) -> None:
        self.armed = False
        self.reason = reason
        self._selection = None
        self._last_switch = None
        self._observed.clear()
        await self._restore(now)

    @staticmethod
    def _state_matches(snapshot, mode, target):
        return snapshot.hvac_mode == mode and (
            mode == "off" or _same(snapshot.target_temperature, target)
        )

    def _expected(self, snapshot: ClimateSnapshot, item: _OwnedTarget, now: datetime) -> bool:
        return (
            (snapshot.command_owned and snapshot.hvac_mode in (item.last_mode, item.previous_mode))
            or (
                now <= item.pending_until
                and item.previous_mode == "off"
                and item.last_mode == "heat"
                and snapshot.hvac_mode == "heat"
                and _finite(snapshot.target_temperature)
            )
            or (item.restoring and self._state_matches(snapshot, item.original_mode, item.original))
            or self._state_matches(snapshot, item.last_mode, item.last)
            or (
                now <= item.pending_until
                and self._state_matches(snapshot, item.previous_mode, item.previous)
            )
        )

    async def async_external_change(
        self,
        snapshot: ClimateSnapshot,
        *,
        now: datetime | None = None,
        own_command: bool = False,
        manual_command: bool = False,
    ) -> None:
        """Yield immediately to changed targets or modes on owned thermostats."""
        instant = now or datetime.now(UTC)
        async with self._lock:
            item = self._owned.get(snapshot.entity_id)
            if item and own_command and instant <= item.pending_until:
                return
            if item and manual_command:
                await self._forget(snapshot.entity_id)
                await self._disarm("manual_override", instant)
                return
            if item is None:
                if manual_command and self.armed and snapshot.entity_id in self._observed:
                    await self._disarm("manual_override", instant)
                    return
                previous = self._observed.get(snapshot.entity_id)
                if self.armed and previous is not None:
                    if not snapshot.available:
                        await self._disarm("entity_unavailable", instant)
                    elif not self._state_matches(
                        snapshot, previous.hvac_mode, previous.target_temperature
                    ):
                        await self._disarm("manual_override", instant)
                return
            if not snapshot.available:
                await self._disarm("entity_unavailable", instant)
            elif not self._expected(snapshot, item, instant):
                # This entity belongs to its new controller/user. Other entities
                # can still be released, but never overwrite this one.
                self.armed = False
                try:
                    await self._forget(snapshot.entity_id)
                except Exception as err:
                    self.last_error = type(err).__name__
                await self._disarm("manual_override", instant)

    async def async_cycle(
        self,
        *,
        now: datetime,
        mapped_entities: list[str],
        selected_entities: list[str],
        target_temperature: float,
        setback_temperature: float,
        min_temperature: float,
        max_temperature: float,
        prices_fresh: bool,
        indoor_temperature: float | None,
        indoor_updated_at: datetime | None,
        max_indoor_age_seconds: float = 1800,
        allow_stale_indoor: bool = False,
        ignore_dwell: bool = False,
    ) -> None:
        """Validate inputs, then apply a plan through existing thermostats.

        Autonomous mode can start an Off source and stops non-selected sources.
        Legacy setpoint-only mode requires Heat and uses setback for other sources.
        A floor/ceiling breach yields to original thermostat settings. This is
        not an independent frost or over-temperature protection device.
        """
        async with self._lock:
            if not _aware(now):
                await self._disarm("invalid_time", datetime.now(UTC))
                return
            if not self.armed:
                if self._owned:
                    await self._restore(now)
                return
            if (
                not isinstance(mapped_entities, list)
                or not isinstance(selected_entities, list)
                or not mapped_entities
                or any(not self._entity_id_valid(item) for item in mapped_entities)
                or any(not self._entity_id_valid(item) for item in selected_entities)
                or len(set(mapped_entities)) != len(mapped_entities)
                or len(set(selected_entities)) != len(selected_entities)
                or not set(selected_entities) <= set(mapped_entities)
                or set(self._owned) - set(mapped_entities)
            ):
                await self._disarm("invalid_mapping", now)
                return
            if not all(
                _finite(value)
                for value in (
                    min_temperature,
                    max_temperature,
                    target_temperature,
                    setback_temperature,
                    max_indoor_age_seconds,
                )
            ) or not (
                min_temperature < max_temperature
                and min_temperature <= setback_temperature <= target_temperature <= max_temperature
                and max_indoor_age_seconds > 0
            ):
                await self._disarm("invalid_temperature_limits", now)
                return
            problems = input_issues(
                now=now,
                prices_fresh=prices_fresh,
                indoor_temperature=indoor_temperature,
                indoor_updated_at=indoor_updated_at,
                min_temperature=min_temperature,
                max_temperature=max_temperature,
                max_indoor_age_seconds=max_indoor_age_seconds,
                allow_stale_indoor=allow_stale_indoor,
            )
            if problems:
                await self._disarm(problems[0]["code"], now)
                return
            snapshots: dict[str, ClimateSnapshot] = {}
            try:
                for entity_id in mapped_entities:
                    snapshot = await self.adapter.read(entity_id)
                    if snapshot is None or not self._snapshot_usable(
                        snapshot, entity_id, allow_off=self.autonomous
                    ):
                        await self._disarm("unsafe_entity", now)
                        return
                    item = self._owned.get(entity_id)
                    if item and not self._expected(snapshot, item, now):
                        await self._forget(entity_id)
                        await self._disarm("manual_override", now)
                        return
                    if (
                        item
                        and now > item.pending_until
                        and not self._state_matches(snapshot, item.last_mode, item.last)
                    ):
                        await self._disarm("command_not_acknowledged", now)
                        return
                    previous = self._observed.get(entity_id)
                    if (
                        item is None
                        and previous is not None
                        and not self._state_matches(
                            snapshot, previous.hvac_mode, previous.target_temperature
                        )
                    ):
                        await self._disarm("manual_override", now)
                        return
                    problems = climate_issues(
                        snapshot,
                        [("setback", setback_temperature), ("target", target_temperature)],
                        min_temperature,
                        max_temperature,
                        entity_id,
                        autonomous=self.autonomous,
                    )
                    if problems:
                        await self._disarm(problems[0]["code"], now)
                        return
                    snapshots[entity_id] = snapshot
                self._observed = snapshots
                selection = frozenset(selected_entities)
                held_for_dwell = False
                if (
                    not ignore_dwell
                    and selection
                    and self._selection
                    and selection != self._selection
                    and self._last_switch is not None
                    and now - self._last_switch < self._dwell
                ):
                    selection = self._selection
                    held_for_dwell = True
                if selection != self._selection:
                    self._selection = selection
                    self._last_switch = now
                changes = []
                for entity_id, snapshot in snapshots.items():
                    mode = "heat" if not self.autonomous or entity_id in selection else "off"
                    target = (
                        (target_temperature if entity_id in selection else setback_temperature)
                        if mode == "heat"
                        else None
                    )
                    item = self._owned.get(entity_id)
                    if (
                        item
                        and item.last_mode == mode
                        and (mode == "off" or _same(item.last, target))
                    ):
                        continue
                    if self._state_matches(snapshot, mode, target):
                        continue
                    changes.append((entity_id, snapshot, target, mode))
                # Stop the previous source before starting the next one.
                changes.sort(
                    key=lambda change: (
                        change[3] != "off",
                        change[2] is not None
                        and _finite(change[1].target_temperature)
                        and change[2] > change[1].target_temperature,
                    )
                )
                for entity_id, snapshot, target, mode in changes:
                    await self._write(entity_id, snapshot, target, now, mode=mode)
                self.reason = "minimum_dwell" if held_for_dwell else "controlled"
            except Exception as err:  # Device and persistence errors are fail-safe events.
                self.last_error = type(err).__name__
                await self._disarm("control_error", now)

    @staticmethod
    def _snapshot_usable(
        snapshot: ClimateSnapshot | None, entity_id: str, *, allow_off=False
    ) -> bool:
        return (
            snapshot is not None
            and snapshot.entity_id == entity_id
            and snapshot.available
            and (snapshot.hvac_mode == "heat" or allow_off and snapshot.hvac_mode == "off")
            and snapshot.temperature_unit == "°C"
            and _finite(snapshot.min_temperature)
            and _finite(snapshot.max_temperature)
            and snapshot.min_temperature < snapshot.max_temperature
            and (
                allow_off
                and snapshot.hvac_mode == "off"
                or _finite(snapshot.target_temperature)
                and snapshot.min_temperature
                <= snapshot.target_temperature
                <= snapshot.max_temperature
            )
        )

    async def _write(
        self,
        entity_id: str,
        snapshot: ClimateSnapshot,
        target: float | None,
        now: datetime,
        *,
        mode="heat",
    ) -> None:
        old = self._owned.get(entity_id)
        self._owned[entity_id] = _OwnedTarget(
            original=old.original if old else snapshot.target_temperature,
            last=target,
            previous=snapshot.target_temperature,
            pending_until=now + self._acknowledgement,
            original_mode=old.original_mode if old else snapshot.hvac_mode,
            last_mode=mode,
            previous_mode=snapshot.hvac_mode,
        )
        try:
            await self.adapter.save_journal(self.journal)
        except Exception:
            if old:
                self._owned[entity_id] = old
            else:
                del self._owned[entity_id]
            raise
        # Storage may await disk I/O. Recheck before writing so a user change
        # during that wait is never overwritten by the planned command.
        current = await self.adapter.read(entity_id)
        if not self._snapshot_usable(
            current, entity_id, allow_off=self.autonomous
        ) or not self._state_matches(current, snapshot.hvac_mode, snapshot.target_temperature):
            await self._forget(entity_id)
            raise RuntimeError("Thermostat changed before the command")
        if self.autonomous:
            await self.adapter.write_state(entity_id, mode, target)
        else:
            await self.adapter.write(entity_id, target)

    async def _forget(self, entity_id: str) -> None:
        item = self._owned.pop(entity_id)
        try:
            await self.adapter.save_journal(self.journal)
        except Exception:
            # Keep durable and memory ownership consistent; restoration still
            # compares the current target before touching this entity.
            self._owned[entity_id] = item
            raise

    async def _restore(self, now: datetime) -> None:
        for entity_id, item in list(self._owned.items()):
            try:
                snapshot = await self.adapter.read(entity_id)
                if snapshot is None or not snapshot.available:
                    continue
                if item.stop_only:
                    await self._restore_stop(entity_id, item, snapshot, now)
                    continue
                if (
                    item.original_mode != "heat"
                    or item.last_mode != "heat"
                    or item.previous_mode != "heat"
                ):
                    await self._restore_modes(entity_id, item, snapshot, now)
                    continue
                if snapshot.hvac_mode != "heat" or snapshot.temperature_unit != "°C":
                    await self._forget(entity_id)
                    continue
                if not _finite(snapshot.target_temperature):
                    continue
                if _same(snapshot.target_temperature, item.original):
                    # The service might not have reached the device yet. Keep
                    # the record until the bounded acknowledgement window ends.
                    if (
                        not item.restoring
                        and now <= item.pending_until
                        and not _same(item.original, item.last)
                    ):
                        continue
                    await self._forget(entity_id)
                elif _same(snapshot.target_temperature, item.last) or (
                    now <= item.pending_until and _same(snapshot.target_temperature, item.previous)
                ):
                    if (
                        not _finite(snapshot.min_temperature)
                        or not _finite(snapshot.max_temperature)
                        or not snapshot.min_temperature <= item.original <= snapshot.max_temperature
                    ):
                        continue
                    if item.restoring and now <= item.pending_until:
                        continue
                    pending_restore = _OwnedTarget(
                        original=item.original,
                        last=item.last,
                        previous=item.previous,
                        pending_until=now + self._acknowledgement,
                        restoring=True,
                    )
                    self._owned[entity_id] = pending_restore
                    try:
                        await self.adapter.save_journal(self.journal)
                    except Exception:
                        self._owned[entity_id] = item
                        raise
                    await self.adapter.write(entity_id, item.original)
                    confirmed = await self.adapter.read(entity_id)
                    if (
                        confirmed is not None
                        and confirmed.hvac_mode == "heat"
                        and _same(confirmed.target_temperature, item.original)
                    ):
                        await self._forget(entity_id)
                else:
                    # Another controller/user owns the target now.
                    await self._forget(entity_id)
            except Exception as err:
                self.last_error = type(err).__name__
                # Never discard the durable journal after an uncertain command.
                # A subsequent disarmed cycle or restart can retry recovery.

    async def _restore_modes(self, entity_id, item, snapshot, now):
        if snapshot.temperature_unit != "°C" or snapshot.hvac_mode not in ("heat", "off"):
            await self._forget(entity_id)
            return
        if self._state_matches(snapshot, item.original_mode, item.original):
            if (
                not item.restoring
                and now <= item.pending_until
                and not self._state_matches(snapshot, item.last_mode, item.last)
            ):
                return
            await self._forget(entity_id)
            return
        if not self._expected(snapshot, item, now):
            await self._forget(entity_id)
            return
        if item.restoring and now <= item.pending_until:
            return
        if item.original_mode == "heat" and (
            not _finite(item.original)
            or not _finite(snapshot.min_temperature)
            or not _finite(snapshot.max_temperature)
            or not snapshot.min_temperature <= item.original <= snapshot.max_temperature
        ):
            return
        restoring = replace(item, restoring=True, pending_until=now + self._acknowledgement)
        self._owned[entity_id] = restoring
        try:
            await self.adapter.save_journal(self.journal)
        except Exception:
            self._owned[entity_id] = item
            raise
        item = restoring
        current = await self.adapter.read(entity_id)
        if current is None or not self._expected(current, item, now):
            return
        await self.adapter.write_state(entity_id, item.original_mode, item.original)
        confirmed = await self.adapter.read(entity_id)
        if confirmed and self._state_matches(confirmed, item.original_mode, item.original):
            await self._forget(entity_id)

    async def async_stop_sources(self, entities, reason, *, now=None):
        """Stop mapped heating after telemetry loss; recovery can only retry Off."""
        now = now or datetime.now(UTC)
        async with self._lock:
            self.armed = False
            self.reason = reason
            self._selection = None
            self._last_switch = None
            for eid in entities:
                if not self._entity_id_valid(eid):
                    continue
                snapshot = await self.adapter.read(eid)
                old = self._owned.get(eid)
                if snapshot and old and not self._expected(snapshot, old, now):
                    await self._forget(eid)
                    continue  # Preserve an intervening manual change.
                if snapshot and snapshot.hvac_mode not in ("heat", "off", "unavailable", "unknown"):
                    continue
                previous = (
                    snapshot
                    if snapshot and snapshot.hvac_mode in ("heat", "off")
                    else self._observed.get(eid)
                )
                hold_stop = bool(
                    old
                    and old.last_mode == "heat"
                    and now <= old.pending_until
                    and (not snapshot or not self._state_matches(snapshot, old.last_mode, old.last))
                )
                item = _OwnedTarget(
                    None,
                    None,
                    old.last
                    if hold_stop
                    else previous.target_temperature
                    if previous
                    else old.last
                    if old
                    else None,
                    now + self._acknowledgement,
                    original_mode="off",
                    last_mode="off",
                    previous_mode=old.last_mode
                    if hold_stop
                    else previous.hvac_mode
                    if previous and previous.hvac_mode in ("heat", "off")
                    else old.last_mode
                    if old
                    else "off",
                    stop_only=True,
                    hold_stop=hold_stop,
                )
                self._owned[eid] = item
                try:
                    await self.adapter.save_journal(self.journal)
                except Exception as err:
                    # No new command without durable intent. Don't restore Heat.
                    self.last_error = type(err).__name__
                    continue
            self._observed.clear()
            await self._restore(now)

    async def _restore_stop(self, eid, item, snapshot, now):
        if snapshot.hvac_mode == "off":
            if item.hold_stop and now <= item.pending_until:
                if not item.restoring:
                    self._owned[eid] = replace(item, restoring=True)
                    await self.adapter.save_journal(self.journal)
                    await self.adapter.write_state(eid, "off", None)
                return
            await self._forget(eid)
            return
        if not (
            snapshot.hvac_mode == item.previous_mode
            and snapshot.target_temperature is None
            and item.previous is None
            or self._state_matches(snapshot, item.previous_mode, item.previous)
            or self._expected(snapshot, item, now)
        ):
            await self._forget(eid)
            return
        await self.adapter.save_journal(self.journal)
        await self.adapter.write_state(eid, "off", None)
        confirmed = await self.adapter.read(eid)
        if (
            confirmed
            and confirmed.hvac_mode == "off"
            and not (item.hold_stop and now <= item.pending_until)
        ):
            await self._forget(eid)

    async def async_test_sources(
        self, entities, target, minimum, maximum, *, acknowledgement_seconds=15
    ):
        """Explicit, bounded device exercise with journaled conditional restoration."""
        results = []
        async with self._lock:
            if self.armed or self._owned or self.testing:
                return [
                    "Pause autonomous control and finish pending recovery before running a heating test."
                ]
            if not entities:
                return ["No heating sources were mapped; no commands sent."]
            self.testing = True
            self.last_error = None
            self.test_manual_entities.clear()
            self.reason = "testing"
            try:
                # Validate every mapping before the first heating command.
                snapshots = {}
                targets = {}
                for eid in entities:
                    snapshot = await self.adapter.read(eid)
                    problems = climate_issues(
                        snapshot, [("test target", target)], minimum, maximum, eid, autonomous=True
                    )
                    if problems:
                        results.extend(p["message"] for p in problems)
                        continue
                    step = snapshot.target_step or 1.0
                    other = (
                        target - step
                        if target - step >= max(minimum, snapshot.min_temperature)
                        else target + step
                    )
                    problems = climate_issues(
                        snapshot,
                        [("second test target", other)],
                        minimum,
                        maximum,
                        eid,
                        autonomous=True,
                    )
                    if problems:
                        results.extend(p["message"] for p in problems)
                        continue
                    snapshots[eid], targets[eid] = snapshot, other
                if len(snapshots) != len(entities):
                    return results + [
                        "No commands sent. Fix the entity mappings, supported Heat/Off modes or target limits shown above."
                    ]
                for eid, initial in snapshots.items():
                    try:
                        for label, mode, temperature in (
                            ("Off", "off", None),
                            ("Heat", "heat", target),
                            ("Temperature setting", "heat", targets[eid]),
                            ("Off after Heat", "off", None),
                        ):
                            if eid in self.test_manual_entities:
                                if eid in self._owned:
                                    await self._forget(eid)
                                raise RuntimeError("Manual device change detected; test stopped")
                            before = await self.adapter.read(eid)
                            if not self._snapshot_usable(before, eid, allow_off=True):
                                raise RuntimeError(
                                    "Device became unavailable or lost its supported temperature/mode information"
                                )
                            item = self._owned.get(eid)
                            if item and not self._expected(before, item, datetime.now(UTC)):
                                await self._forget(eid)
                                raise RuntimeError(
                                    "Another user or automation changed the device; its change was preserved"
                                )
                            # Off is also journaled when it already matches, so
                            # later stages still retain the original Heat target.
                            if item is None:
                                self._owned[eid] = _OwnedTarget(
                                    initial.target_temperature,
                                    before.target_temperature,
                                    before.target_temperature,
                                    datetime.now(UTC),
                                    original_mode=initial.hvac_mode,
                                    last_mode=before.hvac_mode,
                                    previous_mode=before.hvac_mode,
                                )
                                await self.adapter.save_journal(self.journal)
                            await self._write(
                                eid, before, temperature, datetime.now(UTC), mode=mode
                            )
                            async with asyncio.timeout(acknowledgement_seconds):
                                while True:
                                    current = await self.adapter.read(eid)
                                    if current and self._state_matches(current, mode, temperature):
                                        break
                                    if current and not self._expected(
                                        current, self._owned[eid], datetime.now(UTC)
                                    ):
                                        await self._forget(eid)
                                        raise RuntimeError(
                                            "Device changed externally; check competing automations"
                                        )
                                    await asyncio.sleep(0.2)
                            results.append(f"{eid}: {label} acknowledged by Home Assistant.")
                    except Exception as err:
                        results.append(
                            f"{eid}: test failed at {label} ({type(err).__name__}: {err}). Check device availability, its HA integration, supported modes and competing automations."
                        )
                        break
                    finally:
                        if (
                            initial.hvac_mode == "off"
                            and _finite(initial.target_temperature)
                            and eid in self._owned
                            and eid not in self.test_manual_entities
                        ):
                            current = await self.adapter.read(eid)
                            if (
                                current
                                and self._expected(current, self._owned[eid], datetime.now(UTC))
                                and not climate_issues(
                                    current,
                                    [("original target", initial.target_temperature)],
                                    minimum,
                                    maximum,
                                    eid,
                                    autonomous=True,
                                )
                            ):
                                try:
                                    await self._write(
                                        eid,
                                        current,
                                        initial.target_temperature,
                                        datetime.now(UTC),
                                        mode="heat",
                                    )
                                except Exception as err:
                                    results.append(
                                        f"{eid}: inactive target restoration failed ({type(err).__name__}); check the device target."
                                    )
                        if eid in self.test_manual_entities and eid in self._owned:
                            await self._forget(eid)
                        await self._restore(datetime.now(UTC))
                        if eid in self._owned:
                            results.append(
                                f"{eid}: restoration pending. Check the physical thermostat; recovery will retry and control cannot be enabled yet."
                            )
                        else:
                            results.append(
                                f"{eid}: original mode/active target restored, or an external change preserved."
                            )
            finally:
                self.testing = False
                self.reason = "test_finished" if not self._owned else "test_recovery_pending"
        return results
