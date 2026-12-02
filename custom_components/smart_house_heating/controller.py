"""Conservative, Home Assistant independent thermostat setpoint controller.

This module never changes HVAC modes. An adapter may implement ``write`` only
with ``climate.set_temperature``. Arming is intentionally held in memory only.
The journal is written before a command so a restart can release owned targets.
"""

from __future__ import annotations

import asyncio
import math
import re
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Protocol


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


class ClimateAdapter(Protocol):
    """The only effects required by the pure controller."""

    async def read(self, entity_id: str) -> ClimateSnapshot | None:
        """Read a state without device I/O; return None if it does not exist."""

    async def write(self, entity_id: str, target_temperature: float) -> None:
        """Set only this climate entity's temperature; raise on failure."""

    async def save_journal(self, journal: dict[str, Any]) -> None:
        """Durably store the ownership journal, before returning."""


@dataclass
class _OwnedTarget:
    original: float
    last: float
    previous: float
    pending_until: datetime
    restoring: bool = False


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
    ) -> None:
        self.adapter = adapter
        self.armed = False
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
        return {
            "version": 1,
            "owned": {
                entity_id: {
                    "original": item.original,
                    "last": item.last,
                    "previous": item.previous,
                    "pending_until": item.pending_until.isoformat(),
                    "restoring": item.restoring,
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
        if journal.get("version") != 1 or not isinstance(journal.get("owned"), dict):
            raise ValueError("Unsupported or invalid controller journal")
        for entity_id, raw in journal["owned"].items():
            if not self._entity_id_valid(entity_id) or not isinstance(raw, dict):
                raise ValueError("Invalid journal entity")
            if not all(_finite(raw.get(key)) for key in ("original", "last", "previous")):
                raise ValueError("Invalid journal temperature")
            try:
                pending_until = datetime.fromisoformat(raw["pending_until"])
            except (KeyError, TypeError, ValueError) as err:
                raise ValueError("Invalid journal timestamp") from err
            if not _aware(pending_until):
                raise ValueError("Journal timestamps must include a timezone")
            if not isinstance(raw.get("restoring", False), bool):
                raise ValueError("Invalid journal recovery state")
            self._owned[entity_id] = _OwnedTarget(
                float(raw["original"]),
                float(raw["last"]),
                float(raw["previous"]),
                pending_until,
                raw.get("restoring", False),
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

    def _expected(self, snapshot: ClimateSnapshot, item: _OwnedTarget, now: datetime) -> bool:
        return (
            (item.restoring and _same(snapshot.target_temperature, item.original))
            or _same(snapshot.target_temperature, item.last)
            or (now <= item.pending_until and _same(snapshot.target_temperature, item.previous))
        )

    async def async_external_change(
        self, snapshot: ClimateSnapshot, *, now: datetime | None = None
    ) -> None:
        """Yield immediately to changed targets or modes on owned thermostats."""
        instant = now or datetime.now(UTC)
        async with self._lock:
            item = self._owned.get(snapshot.entity_id)
            if item is None:
                previous = self._observed.get(snapshot.entity_id)
                if self.armed and previous is not None:
                    if not snapshot.available:
                        await self._disarm("entity_unavailable", instant)
                    elif snapshot.hvac_mode != previous.hvac_mode or not _same(
                        snapshot.target_temperature, previous.target_temperature
                    ):
                        await self._disarm("manual_override", instant)
                return
            if not snapshot.available:
                await self._disarm("entity_unavailable", instant)
            elif snapshot.hvac_mode != "heat" or not self._expected(snapshot, item, instant):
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
        max_indoor_age_seconds: float = 300,
    ) -> None:
        """Validate inputs, then apply a plan through existing thermostats.

        Every snapshot must already be in heat mode. A schedule with no selected
        source applies setback immediately; dwell never extends a heat schedule.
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
            if prices_fresh is not True:
                await self._disarm("missing_or_stale_prices", now)
                return
            if not _finite(indoor_temperature) or not _aware(indoor_updated_at):
                await self._disarm("missing_indoor_temperature", now)
                return
            age = (now - indoor_updated_at).total_seconds()
            if age < -5 or age > max_indoor_age_seconds:
                await self._disarm("stale_indoor_temperature", now)
                return
            if not min_temperature <= indoor_temperature < max_temperature:
                await self._disarm("indoor_temperature_limit", now)
                return
            snapshots: dict[str, ClimateSnapshot] = {}
            try:
                for entity_id in mapped_entities:
                    snapshot = await self.adapter.read(entity_id)
                    if snapshot is None or not self._snapshot_usable(snapshot, entity_id):
                        await self._disarm("unsafe_entity", now)
                        return
                    item = self._owned.get(entity_id)
                    if item and not self._expected(snapshot, item, now):
                        await self._forget(entity_id)
                        await self._disarm("manual_override", now)
                        return
                    previous = self._observed.get(entity_id)
                    if (
                        item is None
                        and previous is not None
                        and not _same(snapshot.target_temperature, previous.target_temperature)
                    ):
                        await self._disarm("manual_override", now)
                        return
                    if (
                        not snapshot.min_temperature <= setback_temperature
                        or not target_temperature <= snapshot.max_temperature
                        or not min_temperature <= snapshot.target_temperature <= max_temperature
                    ):
                        await self._disarm("entity_temperature_limits", now)
                        return
                    snapshots[entity_id] = snapshot
                self._observed = snapshots
                selection = frozenset(selected_entities)
                held_for_dwell = False
                if (
                    selection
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
                    target = target_temperature if entity_id in selection else setback_temperature
                    item = self._owned.get(entity_id)
                    if item and _same(item.last, target):
                        continue
                    if _same(snapshot.target_temperature, target):
                        continue
                    changes.append((entity_id, snapshot, target))
                # Lower old sources before raising the next one.
                changes.sort(key=lambda change: change[2] > change[1].target_temperature)
                for entity_id, snapshot, target in changes:
                    await self._write(entity_id, snapshot, float(target), now)
                self.reason = "minimum_dwell" if held_for_dwell else "controlled"
            except Exception as err:  # Device and persistence errors are fail-safe events.
                self.last_error = type(err).__name__
                await self._disarm("control_error", now)

    @staticmethod
    def _snapshot_usable(snapshot: ClimateSnapshot | None, entity_id: str) -> bool:
        return (
            snapshot is not None
            and snapshot.entity_id == entity_id
            and snapshot.available
            and snapshot.hvac_mode == "heat"
            and snapshot.temperature_unit == "°C"
            and _finite(snapshot.target_temperature)
            and _finite(snapshot.min_temperature)
            and _finite(snapshot.max_temperature)
            and snapshot.min_temperature <= snapshot.target_temperature <= snapshot.max_temperature
        )

    async def _write(
        self, entity_id: str, snapshot: ClimateSnapshot, target: float, now: datetime
    ) -> None:
        old = self._owned.get(entity_id)
        self._owned[entity_id] = _OwnedTarget(
            original=old.original if old else float(snapshot.target_temperature),
            last=target,
            previous=float(snapshot.target_temperature),
            pending_until=now + self._acknowledgement,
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
        if not self._snapshot_usable(current, entity_id) or not _same(
            current.target_temperature, snapshot.target_temperature
        ):
            await self._forget(entity_id)
            raise RuntimeError("Thermostat changed before the command")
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
