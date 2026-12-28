# Smart house heating for Home Assistant

<!-- ha-marketplace:exclude-start -->
[![Install in Home Assistant Marketplace](https://my.home-assistant.io/badges/marketplace_repository.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=roelsroels&repository=smart-house-heating&category=integration)
<!-- ha-marketplace:exclude-end -->

[![Tests](https://github.com/roelsroels/smart-house-heating/actions/workflows/tests.yml/badge.svg?branch=main)](https://github.com/roelsroels/smart-house-heating/actions/workflows/tests.yml)
[![Security](https://github.com/roelsroels/smart-house-heating/actions/workflows/security.yml/badge.svg?branch=main)](https://github.com/roelsroels/smart-house-heating/actions/workflows/security.yml)
[![Marketplace and hassfest](https://img.shields.io/github/actions/workflow/status/roelsroels/smart-house-heating/validate.yml?branch=main&label=Marketplace%20and%20hassfest)](https://github.com/roelsroels/smart-house-heating/actions/workflows/validate.yml)
[![Home Assistant](https://img.shields.io/badge/Home%20Assistant-2026.11.3%2B-blue)](https://www.home-assistant.io/)
[![Marketplace default catalog](https://img.shields.io/badge/Marketplace-default%20catalog-blue)](https://github.com/roelsroels/smart-house-heating#install)
[![License: MIT](https://img.shields.io/badge/License-MIT-green)](LICENSE)

Compare electricity and gas heat costs, see a rolling heating plan, and optionally let Home Assistant adjust the setpoints of explicitly selected thermostats.

**This integration starts in advisory mode. Installing or configuring it does not enable automatic heating control.** The separate, confirmed **Test heating** action can briefly operate your mapped devices. The integration does not discover or assume any heating-device interface. Keep your existing thermostat and equipment safety settings in place.

## Screenshots

The actual 0.6.0 interface in a local Home Assistant demo, using simulated prices and temperatures. Click an image to view it at full size.

**Planning dashboard** — two hours of recorded advice, the 24-hour source plan, current-time marker and explanations for upcoming switches.

[![Planning dashboard with the current-time marker, blue heat-pump periods, orange Gas/CV heating periods and upcoming source changes](docs/screenshots/planning.png)](docs/screenshots/planning.png)

**Simple configuration** — choose existing price and temperature entities, then set comfort and setback.

<table>
  <tr><th>Energy prices</th><th>Room temperature</th></tr>
  <tr>
    <td valign="top"><a href="docs/screenshots/energy-prices.png"><img src="docs/screenshots/energy-prices.png" width="440" alt="Energy prices configuration with electricity and gas sensors and confirmation of taxes and fees"></a></td>
    <td valign="top"><a href="docs/screenshots/room-temperature.png"><img src="docs/screenshots/room-temperature.png" width="440" alt="Room temperature configuration with an existing temperature entity, comfort target and setback target"></a></td>
  </tr>
</table>

<details>
<summary>Advanced metrics: inputs, device profiles and calculation assumptions</summary>

The optional detail view explains the values behind the plan and their origin. Live input diagnostics can be expanded separately.

[![Advanced metrics showing current prices and heat costs, source profiles, assumptions and each value's origin](docs/screenshots/advanced-metrics.png)](docs/screenshots/advanced-metrics.png)

</details>

<details>
<summary>Test heating: explicit confirmation and per-device results</summary>

The optional functional test can briefly start the mapped heaters. It checks HA mode/temperature acknowledgements and conditionally restores their original settings.

[![Test heating confirmation](docs/screenshots/test-heating.png)](docs/screenshots/test-heating.png)
[![Per-device heating test results](docs/screenshots/test-results.png)](docs/screenshots/test-results.png)

</details>

## Features

- Uses price sensors already present in Home Assistant by default. Supported forecast formats and units are recognised automatically; no duplicate price integration is required.
- Optionally retrieves EnergyZero's all-in VAT-inclusive electricity/gas prices directly. Reuses a selected HA hourly weather forecast, with Open-Meteo available when no HA weather entity is selected.
- Preserves the website's estimated COP, heat-demand, Gas/CV heating efficiency and heat-cost calculations, including heat-pump/gas/hybrid recommendations.
- Builds up to 24 consecutive hourly slots, including the current hour. The plan grows across midnight as soon as published next-day prices arrive. Missing electricity intervals are never filled with an invented tariff.
- Uses a gas sensor's optional `all_in_prices` forecast automatically, switching to the published next gas-day tariff at its own start time. Daily prices can stay cached throughout their explicit validity period.
- Tests selected price mappings against live entity data before setup/configuration can be saved. Source fetch time and HA report time are shown separately; successfully parsed alternatives are suggestions only.
- Shows read-only control readiness, all scheduled thermostat range/step conflicts, and a complete weekly schedule before Enable. Advisory mode remains available when controls are blocked.
- Applies a weekly local-time comfort schedule and setback temperature. Exposes prices, estimated heat costs, demand, COP, current advice, next source change, plan details and control status.
- Includes a dashboard card modeled on the website: next-switch explanation, a continuous hourly source timeline, outdoor temperatures and upcoming changes. Detailed inputs and assumptions are available in **Advanced metrics**.
- Optionally starts/stops the mapped climate entities and adjusts their targets in explicitly acknowledged autonomous mode, with explicit mappings, bounded temperatures, fresh inputs, manual override and conditional recovery of owned setpoints.

This compares estimated costs per scheduled hour. It does not model a building's thermal storage, promise room temperatures, preheat for negative prices, or directly allocate kilowatts between devices. A hybrid recommendation requests the scheduled target on both thermostats; actual heat delivery remains their responsibility. In autonomous mode, the selected source receives Heat mode and the scheduled target; non-selected sources receive Off. Setback is the target outside comfort windows, rather than a way to leave non-selected sources running.

<!-- ha-marketplace:exclude-start -->
## Install

1. Go to **Settings → Marketplace** (HACS) and search for **Smart house heating**.
2. Select **Smart house heating**, choose **Install**, and follow the setup prompts.

Smart house heating is in the default Marketplace catalog and requires **Home Assistant 2026.11.3 or newer**. You can start setup immediately after installation. Restart Home Assistant after updates.

**Manual installation** — Copy `custom_components/smart_house_heating` into the `custom_components` folder in your Home Assistant configuration directory. Restart Home Assistant, then go to **Settings → Devices & services → Add integration** and select **Smart house heating**.

<!-- ha-marketplace:exclude-end -->

## Configure

Open **Settings → Devices & services → Smart house heating → Configure**. Everyday settings are **Room temperature**, **Heating sources**, **Energy prices**, **Weekly schedule** and **Heating mode**. Use one entry per room/zone; a thermostat can belong to only one entry.

1. Name the zone and choose existing HA prices or EnergyZero.
2. Select the heating sources and their existing climate entities. Mapping is optional for advice. HA names and registered device models are reused where available.
3. Choose a room-temperature sensor or a thermostat's measured room temperature, then set comfort and setback. An unambiguous mapped temperature source is suggested; new setback defaults take reported device minima into account.
4. Choose electricity and gas price sensors and confirm your actual taxes/fees are included. Supported forecasts, intervals and units are detected automatically. A short **Price check** reports usable coverage. Gas is hidden when that source is disabled.
5. Set weekly comfort periods, then choose Advice or Autonomous heating. Autonomous mode requires permission to start/stop mapped sources and change targets. Saving leaves control off: enable **Autonomous heating control** explicitly when ready. Each new enabled session creates an HA notification.

A single available HA hourly weather entity is selected during new setup and identified on the room screen. Otherwise Open-Meteo uses the location from HA settings. Change weather, device performance, room estimates, control limits, tariff corrections or a custom price format under **Advanced**. **Input details and checks** holds full timestamps, freshness notes and diagnostics; these no longer fill the normal setup screens. No YAML/JSON editing is required.

Thermal capacity, COP correction and gas efficiency usually are not provided by HA. The website examples remain the initial assumptions: `4.5 kW`, `100%` COP correction, `90%` gas efficiency and `9.77 kWh/m³`. Review **Advanced → Device profile** using your device documentation. Reported device bounds/steps are still checked before control; unreported performance is never presented as detected. Existing custom settings are preserved when ordinary settings are edited. See the [configuration guide](docs/configuration.md).

Use **Configure → Test heating** to explicitly exercise submitted mappings: Off, Heat, two bounded targets, then Off and conditional restoration. The confirmation warns that heating can start briefly. A progress screen waits for HA state acknowledgements and lists per-device results and concrete fixes; no test runs merely by opening configuration. Physical heat delivery is not measured by this test.

The default room-reading age limit is **30 minutes**; change it under **Advanced → Control limits**. Under **Heating mode**, choose **Turn all sources off** (default, pauses control) or **Keep the last-known cheapest source** (stays autonomous using thermostat regulation). The latter applies to an expired, previously valid numeric room reading. Missing/invalid readings, stale prices/weather, device limits and manual changes still take precedence. Existing entries keep their previously configured age limit until you change it.

Room-reading expiry alone keeps advisory planning visible with the reading marked estimated. If prices/weather become unusable, available last-known advice and estimates remain visible with a prominent cached-data notice; they cannot authorize control. The green Enable button opens the integration’s configuration page first when autonomous permission has not been configured.

Review the plan and control readiness before enabling. Manual target/mode changes pause control. Control stays off after restart, reload or configuration changes.

## Home Assistant screens and dashboard

Configuration stays under **Settings → Devices & services → Smart house heating → Configure**. The separate dashboard card follows the website's planning view, with a prominent next change and explanation, a continuous hourly bar, temperatures, consistent source colors and a list of upcoming switches. Two hours of previously recorded advice appear before the current hour; this is advice history, not proof of actual heater activity. New installations show empty history until observations have been recorded. Use **Advanced metrics** to inspect current inputs, their origin, configured source profiles and calculation assumptions.

After installing or updating and restarting Home Assistant, refresh the browser/app. Open your dashboard, choose **Edit dashboard → Add card → Smart house heating**, and select your zone's **Forward plan** sensor in the visual editor. No resource URL, YAML, JSON or separate frontend download is required. The integration loads its bundled card automatically; it does not create or alter any dashboard for you.

The card starts as advice only. Its optional control button must be enabled in the card editor and bound to this zone's Autonomous heating control switch (previously Automatic heating control). Reading the plan or opening Advanced metrics never enables control. Displayed switch moments are forecast recommendations; manual override, source dwell, schedules, freshness and the actual thermostats can prevent or delay control. Expired or missing plan data is labelled unavailable or cached, without presenting old recommendations as current.

## Existing Home Assistant prices

New setups recognise supported `prices`, `today`/`tomorrow`, and `raw_today`/`raw_tomorrow` record lists, including Tibber `startsAt`/`total` and common `start`/`end`/`price` or `value` formats. Explicit units determine conversion to EUR/kWh or EUR/m³. Units do not establish whether taxes/fees are included; that remains your confirmation.

Forecast ends remain authoritative. When ends are absent, regular 15/30/60-minute timestamp spacing supplies the interval; missing intervals remain gaps. Unknown units, conflicting series and unrecognised formats require a different sensor or **Advanced → Automatic or custom price format**. The first setup also offers **Custom price format** after an unsuccessful check.

Existing explicit mappings are preserved. Choosing a different electricity sensor in the normal price screen opts that selection into recognition. Use Automatic recognition in Advanced to switch an existing mapping explicitly. A source's configured `fetched_at` or equivalent remains authoritative: republishing an old tariff cannot replace its timestamp. Full details are in [configuration and freshness](docs/configuration.md).

## Safety and limits

Autonomous control supports Celsius climate entities that report **heat** and **off** modes and a single target temperature. A device may be Off when control starts. Commands use Home Assistant climate services; raw relays and equipment safety limits are not changed. Unsupported or unavailable entities prevent control. Source dwell is disabled by default (`0` seconds), so it adds no delay to planned source changes. An optional delay can be set under **Advanced → Control limits**; safety checks and manual override take priority. Existing saved dwell settings are retained; set the value to `0` to disable an existing delay.

Missing or stale prices/weather, invalid mappings, temperature-limit breaches or command failures disarm control. Room-reading timeout defaults to switching sources Off and pausing; the explicitly selected keep-cheapest policy instead continues through the mapped thermostat. Ordinary pauses conditionally restore original setpoints; timeout shutdown retries Off only. Ownership must still be established; a user's changed target is preserved. Recovery data is stored locally before commands and retried if a device is unavailable. A failed or delayed device command cannot be made safe by software alone; keep independent equipment and thermostat protections active. Read the [exact safety behavior and limitations](docs/safety.md) before enabling control.

## Development and security

Run these commands only in an isolated development environment. The test runtime uses the `meteorjson` compatibility shim and a [patched Pillow source build](SECURITY.md#test-runtime-pillow). Building Pillow requires a C compiler and development headers for JPEG and zlib. Update a running Home Assistant installation through its normal update process.

```sh
python3.14 -m venv .venv
. .venv/bin/activate
python -m pip install 'homeassistant==2026.11.3' -r requirements-dev.txt
python -m pip uninstall -y orjson
python -m pip install --no-deps -r requirements-ci-overrides.txt
python scripts/verify_pillow.py
python scripts/verify_json_backend.py
pytest -q
ruff check custom_components tests scripts
ruff format --check custom_components tests scripts
bandit -r custom_components scripts
pip-audit --local --progress-spinner off
pip-audit --local --vulnerability-service osv --strict --progress-spinner off
node --test tests/frontend/*.test.mjs
```

CI runs Python and dashboard JavaScript tests, static Python security analysis, dependency auditing, Marketplace validation and hassfest on pushes/PRs to `main`, weekly and on demand. The dashboard has no external JavaScript dependencies or CDN calls. Action code and validator images use immutable references, jobs have bounded runtime, and repository permissions are read-only. Badges describe these checks, not a safety certification or an upstream review. This project ships a custom integration and no production container image; there is no hosting rebuild or container deployment step. Restart Home Assistant and refresh its frontend after updates.

[Architecture and parity notes](docs/architecture.md) · [Changelog](CHANGELOG.md) · [Security policy](SECURITY.md) · [Report an issue](https://github.com/roelsroels/smart-house-heating/issues)
