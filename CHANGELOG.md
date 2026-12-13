# Changelog

## 0.6.4 — Published next-day gas forecasts

- Read a gas sensor's optional `all_in_prices` forecast automatically, using each published gas day's own price and validity. Restore a full 24-hour plan when electricity, gas and weather cover the horizon, without carrying today's gas price across the boundary.
- Keep market-price cache rows separate from all-in tariffs; apply the configured unit conversion once. Mapping checks show published gas coverage. Reject conflicting or overlapping records, invalid prices and future fetch timestamps; missing future gas days still shorten the plan.
- Preserve daily caching, original fetch times and explicit published expiry.

Update and restart Home Assistant. Control remains paused until explicitly enabled.

## 0.6.3 — Cached daily gas tariff validity

- Honour gas sensors' published `valid_from` / `valid_until` interval in mapping checks and planning, so a daily tariff fetched before its gas day starts is not incorrectly rejected by the fetch-age carry limit. Preserve the actual fetch timestamp, reject invalid/expired/future intervals, and never extend an explicit published expiry.

Update and restart Home Assistant. Control remains paused until explicitly enabled.

## 0.6.2 — Async timezones and patched test dependencies

- Resolve configured timezones and the EnergyZero Amsterdam date zone with Home Assistant’s async timezone loader before use. Keep the resolved setup/flow zones alive for synchronous model validation and pass timezone objects to planning and input coverage checks.
- Avoid first-load timezone database reads on the event loop, including setup and mapping checks in installations outside the Netherlands. Preserve local schedule, DST and Dutch provider-date behavior; reject unknown zones instead of falling back silently.
- Add cold-cache regression checks that fail on event-loop timezone database parsing, plus provider dates around both DST transitions.
- Replace vulnerable `orjson` code in the isolated HA test environment with pinned `meteorjson` and its compatibility shim. Verify the replacement in both workflows and keep the full dependency audit enforced. HACS runtime requirements and installed HA core packages are unchanged.

Update and restart Home Assistant. Control remains paused until explicitly enabled.

## 0.6.1 — Recorder fix and optional source dwell

- Keep cached advisory slots and metrics available on the live dashboard without storing them in Recorder, preventing the forward-plan sensor from exceeding Home Assistant's attribute-size limit.
- Disable source dwell by default (`0` seconds), so planned source changes are not delayed by a default hold period. Keep an optional positive delay under Advanced → Control limits and explain how to disable it in English/Dutch.
- Allow `0` in both the configuration form and saved settings. Existing saved dwell values are preserved; set them to `0` to disable the delay on an existing installation.

Update and restart Home Assistant, then refresh the browser/app. Review Advanced → Control limits if you want to disable an existing dwell setting. Autonomous control stays paused after restart until explicitly enabled.

## 0.6.0 — Heating checks, timeout response and advice history

- Add an explicitly confirmed Configure → Test heating action with progress, per-device Off/Heat/temperature acknowledgement checks, actionable results and conditional recovery.
- Redirect Enable to the integration configuration page when autonomous permission is missing. Correct the misleading recovery-pending badge during normal armed operation.
- Show two hours of persisted previous advice before the forward plan. Unknown history remains empty; historic advice is not reported as physical heater activity.
- Default room-temperature age to 1800 seconds (30 minutes). Add all-off/pause (default) and keep-last-known-cheapest/autonomous timeout responses; other inputs and thermostat safeguards remain enforced. Stop recovery retries Off only.
- Keep advice when a room reading expires and show clearly labelled cached advice/metrics when price/weather data fails. Preserve usable electricity data when gas input fails.
- Add the Marketplace install badge and prepare catalog submission metadata/documentation.

Update and restart HA, then refresh the browser/app. Review Heating mode → timeout response and Advanced → Control limits; existing age limits are retained. Configuration tests require an explicit confirmation and send real commands only when the user runs them.

## 0.5.0 — Simple setup with existing HA inputs

- Reduce normal forms to sensor/entity choices, comfort/setback temperatures, weekly periods and heating mode. Move technical mapping, performance, corrections and limits to separate Advanced screens with visible defaults.
- Recognise supported forecast lists/fields, intervals and explicit units automatically for new setups. Keep source freshness, missing-price gaps and conflict checks; retain custom mappings for existing installations and offer custom repair during first setup.
- Reuse HA device names/models and measured thermostat room temperatures. Suggest unambiguous compatible inputs and new target defaults from reported device information.
- Reuse an existing HA hourly weather forecast, retaining its source age. Identify the selected weather source and retain Open-Meteo when no HA forecast is selected.
- Shorten price/readiness reviews, remove repeated price-check screens and put full read-only diagnostics under Advanced. Preserve existing custom parameters during everyday edits.

No heating commands are sent by configuration or input detection. Updating/reloading leaves the session control switch off. Existing performance assumptions remain examples to review against equipment documentation.

## 0.4.0 — Autonomous heating and guided configuration

- Add an explicit Autonomous heating run level: start selected mapped climate entities from Off, set the scheduled temperature, and stop non-selected sources. Use declared Heat/Off capabilities and preserve source dwell.
- Require UI acknowledgement before granting on/off/target permission. Show the warning beside Enable and create an HA notification for each newly enabled session; restart/reload never rearms control.
- Journal modes as well as targets, recover previous states conditionally, and preserve manual overrides and existing thermostat protections. Existing setpoint journals remain readable.
- Treat a missing optional temperature step as a warning instead of an incompatibility.
- Group native configuration into clear source selectors, collapsed device/advanced profiles and a dedicated run-level screen, with English/Dutch labels.

After updating and restarting, open **Configure → Autonomous control and permission** and choose the intended run level. Existing installations remain in Advice until permission is explicitly granted. No live heating settings are modified by development or tests.

## 0.3.2 — Recover automatically after startup

- Keep successfully fetched weather independently when mapped price entities are not ready during startup. Rebuild and publish the plan when those entities become available.
- Recheck mapped inputs after Home Assistant finishes starting, covering values that arrived before subscriptions were attached.
- Retry temporary provider failures after 30 seconds with backoff capped at five minutes; return to the normal 15-minute poll after recovery.
- Stop local minute/state updates from resetting the remote provider timer, which could otherwise postpone polling indefinitely.
- Retain source freshness checks and advisory mode after restart; no control is enabled by data recovery. Cancel startup subscriptions on unload and discard provider results arriving after unload.

Restart Home Assistant once after upgrading. On subsequent starts, wait for the configured input entities to become ready; a manual integration reload should no longer be necessary.

## 0.3.1 — Current-time marker

- Add a contrasting Now/Nu time marker at the exact current position in the planning bar, including the displayed local time.
- Move the marker with the existing 30-second refresh, preserve hour selection, and hide it when the plan is stale or uncovered. Position uses elapsed time across midnight and DST changes.
- Refresh the bundled card URL for the new version. Restart Home Assistant and refresh the browser/app after updating.

## 0.3.0 — Verify inputs and control readiness

- Add read-only Test mapping to setup and Configure: show actual values, units, fetch/report ages, forecast fields, usable coverage and parsed suggestions without changing entity selections.
- Honor source `fetched_at` (or configured equivalent) before HA `last_reported`; reject invalid/stale declared source timestamps and visibly identify unknown fetch time.
- Require real validity bounds for current-state tariffs; never expand a 15-minute tariff into an hour. Explain gaps today separately from unpublished tomorrow.
- Show all control blockers before Enable using shared controller checks. Validate every weekly comfort/setback target against every thermostat's range and reported step; preserve advisory use.
- Preview the entire local weekly schedule and warn separately about central thermostat scope and explicit loaded automations that can turn mapped entities off.
- Add a Control readiness sensor and dashboard readiness/input diagnostics; enforce fresh readiness in the card and recheck in the backend without arming unsafe controls.
- Native `tibber.get_prices` retrieval remains follow-up work. No live heating settings are changed by development or tests.

### Upgrade

Restart Home Assistant and refresh the browser/app. Existing price sensors must expose supported units. Current-price-only mappings now need explicit validity timestamps; map a real forecast for quarter-hour/daily planning. Missing thermostat step metadata blocks automatic control, while advice remains available. Review Test mapping and Control readiness before enabling.

## 0.2.0 — Website-style dashboard

- Add the bundled Smart house heating dashboard card and visual card editor, loaded automatically with the integration.
- Match the website's next-switch explanation, continuous hourly strategy bar, outdoor-temperature labels and upcoming switch list, with consistent Heat pump (Airco), Gas/CV heating and Hybrid colors.
- Move detailed inputs, source profiles and calculation assumptions into an Advanced metrics tab with value provenance.
- Keep dashboard presentation separate from integration configuration and backend control safeguards; expire stale plans and make control opt-in.
- Add JavaScript dashboard and frontend-registration tests alongside the existing Python safety checks.
- Honor the separate gas-tariff age limit for existing Home Assistant sensors that report only daily, while retaining strict electricity and weather freshness checks.
- Add Marketplace categories for heating and energy prices.

## 0.1.0 — MVP

- Separate HACS-compatible Home Assistant custom integration based on slim-verwarmen's COP, heat-demand and source-cost comparison.
- Existing Home Assistant price-entity mappings, explicit unit/forecast schema configuration, and optional direct EnergyZero price retrieval.
- Open-Meteo outdoor forecast and a rolling plan of up to 24 published-price hours, including next-day prices when available.
- Configurable Heat pump and Gas/CV heating profiles, entity mappings, weekly comfort windows, setback, temperature constraints and source dwell time.
- All settings through Home Assistant setup/Configure forms, including weekday/time/temperature selectors to add, edit and remove schedule windows; no configuration-file editing required.
- Smart house heating project name, clear Gas/CV heating labels, and metric explanations with the original website's device examples marked for verification against installation documentation.
- Native Home Assistant configuration and advisory entities; dashboards assembled in Home Assistant's card editor. Proposed visual timeline cards remain design previews.
- Advisory sensors and an explicit, session-only automatic-control switch.
- Thermostat-only setpoint control, manual override, freshness checks, conditional restoration and restart recovery journal.
- Tests, HACS/hassfest validation, static security analysis and dependency auditing with bounded read-only CI.
