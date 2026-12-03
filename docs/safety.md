# Control behavior and limits

Installation, setup and ordinary advisory refreshes do not operate heating devices. Automatic control must be explicitly enabled using the integration's switch for the current Home Assistant session. The enabled state is never restored after restart, reload or configuration changes.

The bundled dashboard card displays the cost plan and its reasons; the forecast's switch times are recommendations, not guaranteed device actions. Opening Planning or Advanced metrics never arms control. The optional card control button is hidden by default and can operate only the matching zone's integration switch, through the same backend safeguards. It cannot call a thermostat or raw heating switch directly. A stale card cannot enable control; pausing an already armed controller remains available through its actual integration switch.

The read-only **Control readiness** report uses the same room and thermostat predicates as the controller and lists all detected blockers. A valid price plan alone is not permission to control. Setup/configuration checks send no heating commands and offer explicit advisory-only saving while thermostat blockers remain. Native Tibber forecast retrieval is outside this release.

## Commands

The sole supported control action is `climate.set_temperature` on explicitly mapped entities. The integration does not change an entity's HVAC mode, turn a source on/off, operate relays or scripts, set equipment safety limits, alter another integration's configuration, or write Home Assistant's existing schedules.

Before a control cycle can write, every enabled source must have its own available Celsius climate entity already in `heat` mode, with support for a single target temperature. Current targets, scheduled targets and setback must be compatible with the configured and device bounds. Every weekly target is checked, including overnight/weekend setback, before arming and on supervision. A device must report a valid target step that supports the requested values; targets are not silently rounded. Unsupported mappings keep control off.

The recommended source receives the current schedule target. Unselected sources receive setback. A hybrid recommendation applies the target to both thermostats and does not guarantee a particular power split. Thermostats and their equipment continue to decide whether to heat. Setback is not an off command: an unselected source may heat below setback. A heat pump's configured capacity is a planning assumption, not a device limit imposed by this integration.

Choose mappings whose thermostat scope matches the configured room or zone. A central Gas/CV heating thermostat may affect other rooms. The integration does not infer hydraulic zones, shared plant behavior or downstream thermostat relationships, and cannot guarantee isolation of other rooms.

The source dwell interval limits economic switching. Safety checks and manual override bypass it. Turning a schedule down to setback remains subject to regular recomputation; future plan entries are advice, not queued device commands.

## Conditions that release control

The integration disarms and attempts conditional restoration when:

- The current price/weather plan is missing, malformed, uncovered or older than the configured maximum age.
- The indoor sensor is missing, nonnumeric, not Celsius, too old, or outside the configured room bounds. A room reading at the maximum is a limit breach; the minimum itself is allowed.
- A mapped thermostat is removed, unavailable, unsupported, outside valid limits or changed out of heat mode.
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
