# Control behavior and limits

Installation, setup and ordinary advisory refreshes do not operate heating devices. Automatic control must be explicitly enabled using the integration's switch for the current Home Assistant session. The enabled state is never restored after restart, reload or configuration changes.

The bundled dashboard card displays the cost plan and its reasons; the forecast's switch times are recommendations, not guaranteed device actions. Opening Planning or Advanced metrics never arms control. The optional card control button is hidden by default and can operate only the matching zone's integration switch, through the same backend safeguards. It cannot call a thermostat or raw heating switch directly. A stale card cannot enable control; pausing an already armed controller remains available through its actual integration switch.

The read-only **Control readiness** report uses the same room and thermostat predicates as the controller and lists all detected blockers. A valid price plan alone is not permission to control. Input and readiness checks send no heating commands. The separate **Test heating** action requires confirmation and can operate devices. Detailed diagnostic data is available under Advanced, while ordinary forms show the decisions and current blockers. Advice can be saved while thermostat blockers remain. Native Tibber forecast retrieval is outside this release.

## Commands

Autonomous mode uses Home Assistant's `climate.set_temperature` with Heat mode for selected sources, and `climate.set_hvac_mode` with Off for non-selected sources. Every enabled source must explicitly report support for Heat/Off and a single Celsius temperature target. Existing devices may start from Off; missing off-state target temperatures do not block activation. Temperature bounds must still be reported. Other modes such as Cool/Auto are not taken over automatically.

The UI defaults to Advice only. Users select Autonomous heating and acknowledge its permissions in Configure before the session switch can enable it. The dashboard shows an on/off/target warning and HA creates a notification when a new autonomous session is enabled. Upgrading an existing installation does not silently grant the new permission.

Selected sources receive the schedule target. Non-selected sources are switched Off. Hybrid selects both sources; their thermostats still determine actual heat delivery. Outside comfort windows, the selected source uses setback. Targets must match reported bounds and, when provided, step size. A missing optional step is a warning, not proof of an invalid target; requested device changes are supervised and unacknowledged commands pause control.

The controller records original modes and active setpoints before commands. Ordinary pause, data failure or restart conditionally restores these where ownership remains clear. Room-reading timeout shutdown is the exception: it records and retries Off only. An originally Off source returns to Off; its hidden/off-state temperature is not fabricated. Raw relays, device limits and existing hardware protection are never bypassed. A failed or delayed network command can leave a device retaining its last state; check the device if recovery remains pending.

Choose mappings whose thermostat scope matches the configured room or zone. A central Gas/CV heating thermostat may affect other rooms. The integration does not infer hydraulic zones, shared plant behavior or downstream thermostat relationships, and cannot guarantee isolation of other rooms.

Source dwell is disabled by default (`0` seconds). When explicitly configured, the interval limits economic switching. Existing saved dwell settings are retained. Safety checks and manual override bypass it. Turning a schedule down to setback remains subject to regular recomputation; future plan entries are advice, not queued device commands.

## Conditions that release control

Except for the separately configured room-timeout response below, the integration disarms and attempts conditional restoration when:

- The current price/weather plan is missing, malformed, uncovered or older than the configured maximum age.
- The indoor sensor is missing, nonnumeric, not Celsius, too old, or outside the configured room bounds. A room reading at the maximum is a limit breach; the minimum itself is allowed.
- A mapped thermostat is removed, unavailable, unsupported, outside valid limits or changed manually by another controller.
- A person or another automation changes a controlled thermostat target or mode.
- A device action or local journal save fails.
- The user turns the control switch off, or the integration unloads/reloads.

A data-fetch failure can use cached data only until its explicit freshness/coverage limit. It does not immediately invalidate an otherwise fresh, already published tariff. Price gaps are never filled by a generic tariff. Current-only prices cannot create a forward day plan.

Cloud updates normally run every 15 minutes. A failed provider request retries after 30 seconds, then backs off to at most five minutes until recovery. The minute/state supervisor publishes local changes without postponing that independent provider timer. A separate supervisor runs every minute and on mapped entity state changes, so stale inputs can release control even when a network update fails. The timer is software supervision, not a real-time or hardware safety guarantee.

## Manual override and ownership

Before sending the first changed target, the controller records the original target and its intended target in a local durable journal. On pause or failure, it restores the original only if the current thermostat target still matches an owned target or a narrowly defined pending transition. A target/mode changed by a user or another controller is preserved. Other owned thermostats can still be released.

The controller allows a short acknowledgement window because some devices report an old target after the service returns. A manual change to exactly the same target, or to the previous target inside that acknowledgement window, cannot always be distinguished from an acknowledgement. Use the integration's OFF switch for an unambiguous manual pause. Avoid competing setpoint automations while this controller is enabled; their changes pause optimization rather than being repeatedly overwritten.

Original settings are snapshots of the setpoint when ownership began. They are not a copy of a thermostat's schedule or future intentions. Existing thermostat schedules can continue to run and will be treated as an external override when their target changes.

## Restart and failed restoration

Startup loads the recovery journal and attempts to release still-owned setpoints. It never re-enables economic control. If a thermostat is unavailable or a write is uncertain, recovery remains pending and is retried during supervision. Re-enabling is refused until existing ownership has been resolved. A changed target is not blindly overwritten using an old snapshot.

If Home Assistant is stopped, the controller cannot run supervision. A device may retain the last requested setpoint until it is released after restart. A failed command, slow device acknowledgement, lost connection, disk error or removed integration can delay or prevent restoration. Check Control status and the physical thermostat if recovery remains pending. Keep independent frost protection, maximum-temperature controls and all equipment interlocks active.

For removal, turn automatic control off while Home Assistant and the thermostats are available, verify the expected targets on each thermostat, then remove the integration. A later manual deletion of integration files cannot by itself restore a device.

## Review before first use

Use advisory mode first and compare the reported tariffs, units, forecasts, COP assumptions and recommendations with your actual contract and devices. Test an explicit enable/pause and a manual override while present. This project has automated tests using simulated thermostats; those do not establish compatibility with any particular real heating installation. No live heating settings are modified as part of project development or CI.

## Reused HA inputs

Automatic price recognition checks supported fields and explicit units; it never infers taxes/fees or substitutes another entity without selection. Unknown or conflicting formats require a user-selected custom mapping. Source fetch timestamps remain authoritative, including existing custom timestamp names. Forecast gaps are retained.

A selected climate entity can provide its measured room temperature (not its target), using the same age and Celsius checks as a sensor. Selected HA hourly weather is obtained read-only; its source timestamp or HA report time is retained instead of stamping a new fetch time on cached source data. Source report time cannot prove the upstream provider's fetch age. Device names/models can come from the registry; thermal performance assumptions still need review against documentation. Price checks, forecast requests and ordinary configuration screens do not change a thermostat. Only the explicitly confirmed functional test sends device commands during configuration.

## Temperature timeouts and functional tests (0.6)

The default maximum room-reading age is 1800 seconds. A timeout while armed sends Off to mapped supported sources and pauses control. Its recovery records contain Off-only intent, so a retry/restart does not restore an earlier Heat setting after this timeout. Unavailable devices or service/storage failures can still leave shutdown pending: the status and diagnostics identify recovery, and a user must check the device when acknowledgement is absent. Manual changes are preserved.

The explicit alternative, Keep last-known cheapest, retains the cheapest single source saved during fresh validated operation and continues the bounded schedule target through its own thermostat. An old numeric room reading is explicitly exempted from the age check for that fallback; missing/invalid/future readings are not. Fresh price/weather coverage, temperature bounds, supported modes, acknowledgements and manual override remain required. Other blockers stop this fallback with Off-only recovery. Restart never rearms control.

Configure → Test heating is a separate, explicitly confirmed live test. The integration must be saved and paused first, without pending ownership. Submitted mappings and room/device limits are checked before commands. The test journals original state, checks Off/Heat/two distinct temperature targets/Off, waits for state acknowledgements, then conditionally restores original modes/targets. A user/automation change aborts further writes to that source. Restoration failures remain journaled and block arming. A test can briefly start heating; state feedback is not a measurement of physical heat output.

The dashboard retains estimated room-based advice after room expiry. When economic inputs fail it can show last-known advice, visibly marked cached. Cached data and history never satisfy current control readiness. The two past hours represent recorded advice, not a recorder of device operation; unrecorded periods are shown as unknown.
