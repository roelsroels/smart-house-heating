# Architecture and planning parity

The integration is separate from the website so Home Assistant packaging, compatibility and control safety can evolve independently. It preserves the website's useful calculations without introducing a second web server, Home Assistant access token, or container deployment.

## Source baseline

The initial calculation port follows [`roelsroels/slim-verwarmen` at `54b0c81`](https://github.com/roelsroels/slim-verwarmen/blob/54b0c81/dist/app.js). The original website is owned by the same GitHub account; this project carries its own MIT license.

The preserved equations are:

```text
Heat-pump heat price = electricity EUR/kWh / estimated COP
Gas/CV heat price = gas EUR/m³ / (gas kWh/m³ × Gas/CV heating efficiency)

Steady demand kW = area × reference heat loss × max(0, target - outside) / 20 / 1000
Warm-up demand kW = max(0, target - inside) × 0.55
Estimated demand kW = clamp(steady demand + warm-up demand, 0.3, 7.5)
```

COP follows the website's interpolated air-to-air curve, defrost allowance between -1 °C and 5 °C, high-target correction, user correction and final clamp from 1.8 to 5.4. This is an indicative curve, not a manufacturer's calibrated performance map.

For two sources, compare Gas/CV heating cost against the heat pump supplying up to configured capacity and gas supplying the remainder. A cheaper heat-pump-based result is `hp` or `hybrid` depending on demand versus capacity. A cost tie uses `gas`, preserving the website. One enabled source is recommended independently of the disabled one. The plan retains negative electricity prices without turning them into a request to overheat the room.

The website's Mitsubishi SCM40ZS-W (`4.5 kW`, COP correction `100%`) and Intergas 28/24A (`90%` efficiency, gas energy `9.77 kWh/m³`) profiles are examples only. Configuration must be checked against the actual installation's equipment documentation and gas-supplier data. These labels do not imply manufacturer-verified performance or built-in device drivers.

## Deliberate safety differences

The original browser calculator may keep manual/cached values and can use a previous value when an hour lacks points. An automated controller must be stricter:

- The plan has at most 24 consecutive hourly intervals starting at the current UTC hour. Quarter-hour prices must completely and uniquely cover each hour; averages are duration-weighted.
- Tomorrow is included only after publication. A price gap truncates the plan rather than extrapolating electricity.
- Gas carry-forward is explicit, bounded and labeled estimated.
- Weather and prices have separate retrieval/report timestamps and explicit age checks.
- Weekly schedules use local wall time, with UTC interval arithmetic across DST changes.
- Current indoor temperature is a demand-model input. Future room temperatures are not simulated, so this is a source-cost optimizer subject to the given schedule, not a building-thermal optimizer.

## Modules

| Module | Responsibility |
| --- | --- |
| `models.py` | Immutable validated source profiles, weekly windows, settings and interval records |
| `providers.py` | Strict all-in EnergyZero parsing, explicitly mapped local forecast parsing, UTC Open-Meteo forecasts and bounded public requests |
| `planner.py` | Pure COP/demand/cost calculation and contiguous hourly plan |
| `input_validation.py` | Read-only entity mapping inspection, explicit validity, source fetch timestamps, unit checks and coverage diagnostics |
| `checks.py`, `readiness.py` | Shared controller/readiness safety predicates, complete weekly preview and separate scope/automation warnings |
| `controller.py` | Pure async safety/ownership state machine and durable recovery contract |
| `coordinator.py` | Home Assistant entity reads, cloud polling, independent safety supervision, storage and set-temperature adapter |
| `config_flow.py` | Grouped UI setup and reloading options, including add/edit/remove weekly schedule forms; setup never arms control |
| `sensor.py`, `switch.py` | Advisory/status entities and explicit non-restored control switch |
| `dashboard.py` | Whitelisted current inputs, metric provenance and explained forecast changes for the card |
| `frontend_registration.py` | One bundled, versioned module registered through Home Assistant's frontend API |
| `frontend/smart-house-heating-card.js` | Website-style planning card, Advanced metrics tab and visual card editor |

Planner and controller tests run without real provider or device calls. Integration tests exercise actual supported Home Assistant interfaces with simulated states and services. CI also runs lint, static security analysis, dependency audit and packaging validation. A passing test run is evidence for the tested behavior, not a certification of a specific home installation.

## Configuration and dashboard

Home Assistant's native configuration flow and Configure options contain all price mappings, source profiles, constraints and schedule editing. The separate bundled dashboard card reads the Forward plan sensor. Its default Planning tab follows the website's next-switch banner, hourly source timeline and upcoming-switch list; its Advanced metrics tab shows current values and whether they are reported, configured, estimated or calculated.

The integration registers one exact public static JavaScript file and uses Home Assistant's supported `frontend.add_extra_js_url` API to load the versioned module. It does not expose the integration's directory, edit Lovelace resource storage or modify dashboard contents. Each card is added and configured through the dashboard UI. The module has no external JavaScript dependencies. Setup is shared across zones and survives entry reloads; after an integration update, restart Home Assistant and refresh the browser to replace the loaded custom element.

The card does not optimize or directly command a thermostat. An explicitly enabled optional control button calls only the matching integration control switch. Backend ownership, manual override and freshness safeguards remain authoritative. Forecast switch times describe the cost plan rather than guaranteed device commands. The card validates coverage and expiry before displaying a current plan.

## Follow-up scope

Real-device adapters beyond compatible climate entities, gas forecast formats beyond `all_in_prices`, multiple sources of the same kind, calibrated thermal storage, preheating, automatic source discovery and default-catalog submission are separate future work. They must preserve explicit ownership, bounded inputs and independent equipment protection.


## Timezone loading

Home Assistant entry setup and configuration flow entry points await `dt_util.async_get_time_zone` through `async_load_time_zones` before model validation. Both the model-default Amsterdam zone and configured schedule zone are kept alive for the lifetime of the coordinator/flow, so the independent models' synchronous timezone validation uses cached objects. Planning and input coverage receive the resolved timezone object. EnergyZero separately resolves Amsterdam asynchronously to choose the provider's Dutch calendar date, independently of the schedule zone. Unknown zones fail validation; they are not replaced with UTC.
