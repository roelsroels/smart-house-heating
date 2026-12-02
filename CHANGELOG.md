# Changelog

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
