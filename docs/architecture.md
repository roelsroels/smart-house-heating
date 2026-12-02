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
| `controller.py` | Pure async safety/ownership state machine and durable recovery contract |
| `coordinator.py` | Home Assistant entity reads, cloud polling, independent safety supervision, storage and set-temperature adapter |
| `config_flow.py` | Grouped UI setup and reloading options, including add/edit/remove weekly schedule forms; setup never arms control |
| `sensor.py`, `switch.py` | Advisory/status entities and explicit non-restored control switch |

Planner and controller tests run without real provider or device calls. Integration tests exercise actual supported Home Assistant interfaces with simulated states and services. CI also runs lint, static security analysis, dependency audit and packaging validation. A passing test run is evidence for the tested behavior, not a certification of a specific home installation.

## Implemented UI and proposed dashboard

The implemented UI is Home Assistant's native configuration flow and Configure options, including all price mappings, source profiles, constraints and schedule editing. The integration also supplies native sensors and a session-only control switch. Users assemble a dashboard with Home Assistant's own card editor; no custom dashboard or frontend plan card is installed by this MVP.

A proposed visual timeline/dashboard is a design preview until its frontend is implemented. It must not be presented as an existing integration screen. The current Forward plan sensor's interval and source-change attributes provide data that a future visual card can render.

## Follow-up scope

Real-device adapters beyond compatible climate entities, rich visual plan cards, gas forecast entity formats, multiple sources of the same kind, calibrated thermal storage, preheating, automatic source discovery and default-catalog submission are separate future work. They must preserve explicit ownership, bounded inputs and independent equipment protection.
