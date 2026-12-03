# Smart house heating for Home Assistant

[![Tests](https://github.com/roelsroels/smart-house-heating/actions/workflows/tests.yml/badge.svg?branch=main)](https://github.com/roelsroels/smart-house-heating/actions/workflows/tests.yml)
[![Security](https://github.com/roelsroels/smart-house-heating/actions/workflows/security.yml/badge.svg?branch=main)](https://github.com/roelsroels/smart-house-heating/actions/workflows/security.yml)
[![HACS and hassfest](https://github.com/roelsroels/smart-house-heating/actions/workflows/validate.yml/badge.svg?branch=main)](https://github.com/roelsroels/smart-house-heating/actions/workflows/validate.yml)
[![Home Assistant](https://img.shields.io/badge/Home%20Assistant-2026.11.3%2B-blue)](https://www.home-assistant.io/)
[![HACS custom repository](https://img.shields.io/badge/HACS-custom%20repository-blue)](https://hacs.dev/docs/faq/custom_repositories/)
[![License: MIT](https://img.shields.io/badge/License-MIT-green)](LICENSE)

Compare electricity and gas heat costs, see a rolling heating plan, and optionally let Home Assistant adjust the setpoints of explicitly selected thermostats. Based on the [slim-verwarmen website](https://github.com/roelsroels/slim-verwarmen).

**This MVP starts in advisory mode. Installing or configuring it does not enable automatic heating control.** The integration does not discover or assume any heating-device interface. Keep your existing thermostat and equipment safety settings in place.

## What the MVP does

- Uses price sensors already present in Home Assistant by default. You explicitly map forecast attributes, units and price fields; no duplicate price integration is required.
- Optionally retrieves EnergyZero's all-in VAT-inclusive electricity/gas prices directly. Open-Meteo supplies the outdoor-temperature forecast in either mode.
- Preserves the website's estimated COP, heat-demand, Gas/CV heating efficiency and heat-cost calculations, including heat-pump/gas/hybrid recommendations.
- Builds up to 24 consecutive hourly slots, including the current hour. The plan grows across midnight as soon as published next-day prices arrive. Missing electricity intervals are never filled with an invented tariff.
- Tests selected price mappings against live entity data before setup/configuration can be saved. Source fetch time and HA report time are shown separately; successfully parsed alternatives are suggestions only.
- Shows read-only control readiness, all scheduled thermostat range/step conflicts, and a complete weekly schedule before Enable. Advisory mode remains available when controls are blocked.
- Applies a weekly local-time comfort schedule and setback temperature. Exposes prices, estimated heat costs, demand, COP, current advice, next source change, plan details and control status.
- Includes a dashboard card modeled on the website: next-switch explanation, a continuous hourly source timeline, outdoor temperatures and upcoming changes. Detailed inputs and assumptions are available in **Advanced metrics**.
- Optionally starts/stops the mapped climate entities and adjusts their targets in explicitly acknowledged autonomous mode, with explicit mappings, bounded temperatures, fresh inputs, manual override and conditional recovery of owned setpoints.

This compares estimated costs per scheduled hour. It does not model a building's thermal storage, promise room temperatures, preheat for negative prices, or directly allocate kilowatts between devices. A hybrid recommendation requests the scheduled target on both thermostats; actual heat delivery remains their responsibility. In autonomous mode, the selected source receives Heat mode and the scheduled target; non-selected sources receive Off. Setback is the target outside comfort windows, rather than a way to leave non-selected sources running.

## Install

Requires Home Assistant **2026.11.3 or newer** and its Python 3.14 runtime. Automated runtime tests currently target **2026.11.3**. This is a custom repository, not a claim of inclusion in the default Marketplace/HACS catalog.

For Home Assistant 2026.11's Marketplace, open **Settings → Marketplace → Add from link** and enter:

```text
https://github.com/roelsroels/smart-house-heating
```

For an existing HACS installation, add that URL under **Custom repositories**, choose **Integration**, and download **Smart house heating**. Follow the install/restart prompt, then open **Settings → Devices & services → Add integration → Smart house heating**.

For manual installation, copy `custom_components/smart_house_heating` to your Home Assistant configuration directory's `custom_components` folder, restart Home Assistant, then add the integration.

## Configure

All integration settings are available through **Settings → Devices & services → Smart house heating → Configure**. The setup groups settings into price source, prices, room/limits, heat sources and schedule. Start without climate mappings to review the plan. Use one entry per room/zone; each thermostat must belong to at most one entry.

1. Select **Home Assistant** to reuse existing electricity/gas price sensors, or **EnergyZero** for direct public API retrieval.
2. With existing entities, explicitly choose the forecast attributes and start/end/value fields. Set conversion factors to **EUR/kWh** for electricity and **EUR/m³** for gas, and confirm whether taxes and supplier fees are included. Apply a surcharge only for costs your input does not already include.
3. Configure the location, room assumptions, comfort/setback temperatures and minimum/maximum bounds. A fresh Celsius indoor-temperature sensor is required before automatic control can operate.
4. Enable **Heat pump** and/or **Gas/CV heating**. Set thermal capacity, COP correction and gas-heating efficiency using your device documentation. Entity mapping is optional for advice and required for every enabled source before control can run.
5. Run **Test mapping**: review the actual state, unit, source age, forecast fields and usable coverage. Repair missing forecasts or incompatible units; confirm taxes/fees yourself.
6. Add weekly comfort windows using weekday, start-time, end-time and temperature selectors. Edit or remove windows in the same screen, or keep no windows for a constant comfort target. Review the [configuration guide](docs/configuration.md).

Choose **Autonomous control and permission** to select **Advice only** or **Autonomous heating**. Autonomous mode requires acknowledgement that mapped sources may be started/stopped and their targets changed. Saving leaves control off; enable it afterwards on the dashboard. Each new enabled session also creates an HA notification. Initial setup and later changes use Home Assistant forms with collapsed device profiles and advanced settings. No configuration-file or JSON editing is required. Add the resulting entities to a dashboard using Home Assistant's card editor.

The website's Mitsubishi SCM40ZS-W example uses `4.5 kW` thermal capacity and `100%` COP correction; its Intergas 28/24A example uses `90%` efficiency and `9.77 kWh/m³` gas energy content. These remain examples, not detected device specifications. Verify the values in your manufacturer's technical documentation and your gas supplier's information. The setup forms provide short explanations beside the fields; the [configuration guide](docs/configuration.md#heat-sources) explains the metrics.

Review **Test mapping** and **Control readiness** in Configure. Check **Forward plan**, **Plan status**, **Recommended source**, **Control readiness** and **Control status** before enabling the **Autonomous heating control** switch. Turning it off pauses optimization and releases setpoints still owned by this integration. Control always returns to off after restart, reload or configuration changes. Other thermostat schedules or a manual setpoint/mode change pause control; explicitly re-enable it when appropriate.

## Home Assistant screens and dashboard

Configuration stays under **Settings → Devices & services → Smart house heating → Configure**. The separate dashboard card follows the website's planning view, with a prominent next change and explanation, a continuous hourly bar, temperatures, consistent source colors and a list of upcoming switches. Use **Advanced metrics** to inspect current inputs, their origin, configured source profiles and calculation assumptions.

After installing or updating and restarting Home Assistant, refresh the browser/app. Open your dashboard, choose **Edit dashboard → Add card → Smart house heating**, and select your zone's **Forward plan** sensor in the visual editor. No resource URL, YAML, JSON or separate frontend download is required. The integration loads its bundled card automatically; it does not create or alter any dashboard for you.

The card starts as advice only. Its optional control button must be enabled in the card editor and bound to this zone's Autonomous heating control switch (previously Automatic heating control). Reading the plan or opening Advanced metrics never enables control. Displayed switch moments are forecast recommendations; manual override, source dwell, schedules, freshness and the actual thermostats can prevent or delay control. Expired or missing plan data is shown as unavailable, without presenting old recommendations as current.

## Existing Home Assistant prices

For a forecast with attributes `raw_today` and `raw_tomorrow`, whose entries contain `start`, `end` and `value`, configure those two attribute names and `value` as the price field. Attribute names and formats vary between integrations; inspect your entity under **Developer tools → States** and map the actual fields.

The default forecast format is a `prices` attribute containing a list of intervals with `start`, `end` and `price` fields. These are fields to select from an existing sensor's data, not a configuration file to create. Enter the matching field names in the integration's price settings.

Use a factor of `1` for EUR/kWh, `0.01` for cents/kWh, or `0.001` for EUR/MWh. Offset-aware timestamps are required. If no end field exists, the explicitly configured interval supplies its duration. Clear the forecast-attributes field to use only the sensor's numeric current state; that can produce **at most the current hour**, but the source must provide explicit `valid_from`/`valid_to` or `start`/`end` validity. A 15-minute tariff never becomes an hourly tariff. A complete forward plan requires published future prices. When present, a source `fetched_at` (or its configured equivalent) controls freshness, even if HA has just republished the entity. Without it, the UI warns that `last_reported` cannot establish when the source actually fetched its tariffs. See [all supported formats and freshness behavior](docs/configuration.md).

## Safety and limits

Autonomous control supports Celsius climate entities that report **heat** and **off** modes and a single target temperature. A device may be Off when control starts. Commands use Home Assistant climate services; raw relays and equipment safety limits are not changed. Unsupported or unavailable entities prevent control. The default source dwell time is 15 minutes; safety checks and manual override take priority.

Missing or stale prices/weather, a missing/stale indoor sensor, invalid mappings, temperature-limit breaches or command failures disarm control. Original setpoints are restored only while ownership can still be established; a user's changed target is preserved. Recovery data is stored locally before commands and retried if a device is unavailable. A failed or delayed device command cannot be made safe by software alone; keep independent equipment and thermostat protections active. Read the [exact safety behavior and limitations](docs/safety.md) before enabling control.

## Development and security

```sh
python3.14 -m venv .venv
. .venv/bin/activate
python -m pip install 'homeassistant==2026.11.3' -r requirements-dev.txt
pytest -q
ruff check custom_components tests
ruff format --check custom_components tests
bandit -r custom_components
pip-audit --local --progress-spinner off
node --test tests/frontend/*.test.mjs
```

CI runs Python and dashboard JavaScript tests, static Python security analysis, dependency auditing, HACS validation and hassfest on pushes/PRs to `main`, weekly and on demand. The dashboard has no external JavaScript dependencies or CDN calls. Action code and validator images use immutable references, jobs have bounded runtime, and repository permissions are read-only. Badges describe these checks, not a safety certification or an upstream review. This project ships a custom integration and no production container image; there is no hosting rebuild or container deployment step. Restart Home Assistant and refresh its frontend after updates.

[Architecture and parity notes](docs/architecture.md) · [Changelog](CHANGELOG.md) · [Security policy](SECURITY.md) · [Report an issue](https://github.com/roelsroels/smart-house-heating/issues)
