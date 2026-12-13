# Configuration

All integration configuration uses Home Assistant's UI. Open **Settings → Devices & services → Smart house heating → Configure** to change price mappings, room assumptions, heat sources, safety constraints or weekly schedules. The normal screens contain entity choices, comfort/setback temperatures, weekly periods and heating mode. Device characteristics, format overrides and control limits are separate **Advanced** options. Saving an option reloads the integration and leaves automatic control off. Heat sources are explicitly mapped. HA entity names, device-registry models, measured climate temperatures and reported thermostat limits are reused; performance ratings are not inferred. Configuration-file and JSON editing are not required.

## Prices already in Home Assistant

Choose `home_assistant` as the price source. The integration reads entities already maintained by your energy integration; it does not need its provider's credentials. New setups recognise supported forecasts and units automatically. The price screen asks only for electricity and gas sensors and confirmation of contract taxes/fees. A unique compatible price sensor can be suggested, but the form still requires review. Gas is hidden when that source is disabled.

Supported automatic lists are `prices`, `today,tomorrow`, and `raw_today,raw_tomorrow`. Recognised records include `start/end/price`, `start/end/value`, `start_time/end_time/price` or `value`, and Tibber `startsAt/endsAt/total`. Ends are used when present. Without ends, supported 15/30/60-minute spacing is inferred; gaps are retained. Conflicting series, unknown units, missing forecasts and invalid timestamps do not become valid prices.

Existing installations retain their explicit mappings. Selecting a different electricity sensor opts that selection into recognition; **Advanced → Automatic or custom price format** changes an existing mapping deliberately.

### Custom price format and tariff details

These fields are optional Advanced settings, not normal setup questions. The first setup offers Custom price format after a failed price check so an unusual sensor can be configured before saving.

| Setting | Meaning / default |
| --- | --- |
| Electricity price entity | An existing `sensor.*` entity |
| Gas price entity | Numeric current gas tariff; required when Gas/CV heating is enabled |
| Electricity forecast attributes | Comma-separated list; default `prices`. Use e.g. `raw_today,raw_tomorrow` only if those actually exist |
| Start / end / value field | Defaults `start`, `end`, `price` |
| Interval minutes | Default `60`; used only when a record lacks an end field. Set `15` for quarter-hour records |
| Electricity price factor | Converts the configured values to EUR/kWh; default `1` |
| Gas price factor | Converts the sensor state to EUR/m³; default `1` |
| Confirm all-in prices | Required confirmation that units and inclusion of VAT/taxes/fees have been checked |
| Electricity / gas surcharge | Adds only your missing contract costs in EUR/kWh / EUR/m³; default `0` |
| Maximum data age | Default `60` minutes; checks source electricity fetch time (when available) and weather retrieval time. Gas uses its separate tariff-age bound |
| Electricity / gas source fetch attribute | Default `fetched_at`; offset-aware ISO timestamp or Unix seconds. A declared invalid timestamp blocks the input rather than falling back |
| Maximum gas carry | Default `36` hours from the latest tariff's start; carried hours are explicitly marked `gas_estimated` |

Use `1` for electricity in EUR/kWh, `0.01` for cents/kWh and `0.001` for EUR/MWh. VAT and supplier fees are not inferred or automatically added. If an entity exposes wholesale prices, convert it into the actual contract tariff or use an appropriate surcharge before trusting its comparison.

The named forecast attributes must contain lists of interval records. For example, a sensor's `prices` list might contain these two records:

| start | end | price |
| --- | --- | --- |
| 2026-12-02T15:00:00+01:00 | 2026-12-02T16:00:00+01:00 | 0.245 |
| 2026-12-02T16:00:00+01:00 | 2026-12-02T17:00:00+01:00 | 0.268 |

For a custom format, inspect the sensor under **Developer tools → States**, then enter matching field names under **Advanced → Automatic or custom price format → Custom format**. You do not create or edit these records in the integration.

A value object such as `price: {value: 0.245}` is also supported. Timestamps may be offset-aware ISO 8601 strings, UTC Unix seconds, or Home Assistant datetime objects. Naive local timestamps are rejected, including ambiguous DST times. Duplicate and overlapping intervals are rejected. Missing intervals truncate the plan; a missing quarter is never replaced with the previous price.

For `raw_today` and `raw_tomorrow` objects containing `start`, `end`, `value`, enter `raw_today,raw_tomorrow` in Forecast attributes, `start` in Start field, `end` in End field, and `value` in Value field.

The tomorrow attribute may be missing until publication. Its absence is normal: the plan shows only available consecutive hours. Attribute data is read on entity changes and during the minute safety check, so a newly published day is incorporated without waiting for a cloud-price poll.

If the provider uses a dictionary keyed by time, nested paths, a separate forecast action, or another unsupported structure, use a compatible forecast sensor or the direct EnergyZero price source in the UI. Native `tibber.get_prices` retrieval is follow-up work; this release does not call it. A future adapter can add other layouts. No supported adapter can create future prices that your source has not published.

### Current-price-only sensors

Clear the forecast-attributes field to use the electricity sensor's numeric state. The source must expose explicit `valid_from`/`valid_to` or `start`/`end` timestamps. The actual interval is clipped to the current hour, never stretched: a 15-minute current price cannot cover the full hour. Without validity timestamps, mapping validation fails. Four quarter-hour forecast records can cover a whole hour; a lone current-state tariff cannot. The resulting plan contains at most one hour. It does not extend into a later hour merely because the same value remains in state storage.

The gas entity supplies its current numeric tariff. When it exposes offset-aware `valid_from` and `valid_until` attributes, the published interval determines validity. A tariff fetched before its gas day starts remains usable throughout that interval without downloading it again or rewriting `fetched_at`. It is never carried past the published expiry. Missing, invalid, expired or future validity metadata blocks that reading. Without validity metadata, the tariff applies to its source fetch hour (HA report hour when fetch time is unknown), then may be carried forward within the configured gas-age bound and marked estimated.

An optional `all_in_prices` attribute is read automatically from the same gas entity. Each record supplies offset-aware `start` and `end`, a numeric `price` in the entity's currency/volume unit, and optionally its original `fetched_at`. Prices must already include the same taxes and supplier fees as the current sensor value. The current record must agree with the sensor's published interval and price. The next published gas day extends the plan using its own tariff, with no carry beyond its end. Gaps remain gaps; a full 24-hour plan requires consecutive electricity, gas and weather coverage. Ordinary `prices` market-cache rows are not consumed as all-in gas forecasts.

```yaml
valid_from: "2026-12-13T06:00:00+01:00"
valid_until: "2026-12-14T06:00:00+01:00"
all_in_prices:
  - start: "2026-12-13T06:00:00+01:00"
    end: "2026-12-14T06:00:00+01:00"
    price: 1.20
    fetched_at: "2026-12-12T18:00:00+01:00"
  - start: "2026-12-14T06:00:00+01:00"
    end: "2026-12-15T06:00:00+01:00"
    price: 1.35
    fetched_at: "2026-12-13T18:00:00+01:00"
```

Freshness prefers the configured source timestamp attribute (`fetched_at` by default). Invalid or future-dated declared fetch times cannot be replaced by a fresh HA report. Old fetch times block electricity and gas without a published validity interval. When the source fetch attribute is absent, `last_reported` is used with a visible warning: it cannot prove the tariff was fetched again. Fetch time, HA report time and their separate ages appear under Advanced → Input details and checks and in dashboard Advanced metrics. Upstream metadata must still be trustworthy.

## Test mapping and control readiness

The price screen leads to a short **Price check** with the current value, verified units, usable coverage and actionable errors. Tomorrow not yet being published is distinguished from a gap today. **Edit price sensors** repairs a selection; **Custom price format** handles an unsupported layout. Successfully parsed alternative entities are suggestions and never silently replace the chosen sensor. Taxes/fees still require your confirmation.

Every saved change rechecks inputs and control readiness without sending heating commands. The review validates every comfort, setback and weekly target against each thermostat's reported range and optional step size. Off is allowed when Heat/Off are supported. Advice can be saved while thermostat controls remain blocked; autonomous permission never enables the session by itself. Full source timestamps, available fields, warnings and control diagnostics are available through **Advanced → Input details and checks**, which returns without saving/reloading.

The dashboard shows readiness and all blockers before Enable, even when advisory planning works. Readiness expires after at most 60 seconds or at the indoor age deadline. Both the button and backend recheck before enabling; a stale/missing readiness result disables Enable while Pause remains available. The **Control readiness** sensor exposes the same report. Central Gas/CV thermostat scope and explicit loaded automations that can turn mapped entities off appear as separate warnings. Inspection cannot resolve device/area targets, templates, scripts or external device schedules; review these yourself. No automation or thermostat mode is changed by a check.

## Autonomous control and permission

Choose **Configure → Heating mode**. The two visible run levels are **Advice only** and **Autonomous heating**. Read the short permission notice and acknowledge on/off and target-temperature changes to select Autonomous. Saving grants permission but does not enable the session switch. Enable it afterwards in the dashboard or through the integration's switch in HA; an HA notification confirms the new session. Restart/reload turns the session switch off; the selected heating mode and permission remain configured.

Map climate entities directly. They must report Heat and Off support, single-target capability, Celsius units and temperature bounds. An Off device can be started without a reported off-state target. The selected source is put into Heat mode at the scheduled target; other sources are put into Off mode, with the old source stopped before the new one starts. Hybrid selects both. Manual changes pause control, including conflicting HA automations. On pause, previous modes and active targets are restored only while ownership can still be established. Missing optional step metadata no longer blocks otherwise valid devices.

Configuration forms contain just the everyday choices. Device profiles, forecast formats, room estimates and safety limits have their own Advanced screens with prefilled values. No YAML/JSON or action scripts are required.

## Startup and automatic recovery

Input entities may become ready after Smart house heating starts. Successful weather retrieval is retained independently, and late price values rebuild the plan automatically. The integration checks inputs again when Home Assistant finishes starting, covering changes that happened before its listeners were attached. Missing or invalid inputs still block a usable plan and control; no remembered plan or invented tariff is substituted.

Provider failures retry after 30 seconds, then 60, 120, 240 and at most 300 seconds. A successful provider refresh restores normal polling every 15 minutes. Minute supervision and entity-state updates never reset that provider deadline. Closing/reloading the integration removes pending startup listeners; results from an already running fetch are ignored after unload. Data recovery leaves automatic control off after restart.

## Direct EnergyZero prices

Choose `energyzero` to retrieve EnergyZero's `all_in_with_vat` series from its public price endpoint. Electricity uses quarter-hour intervals; gas uses gas-day intervals. The endpoint returns surrounding days, including tomorrow after publication. Only the explicitly all-in VAT-inclusive series is accepted; no wholesale series is substituted on failure.

Contract surcharges remain configurable. The default gas carry period allows the latest published gas tariff to cover a limited part of a forward plan, matching the website's approach with an explicit bound. The carried tariff is an estimate, not a published next-day gas price.

## Reusing HA weather and temperatures

The room screen accepts a temperature `sensor.*` or a `climate.*` entity's measured `current_temperature`, in Celsius. It never uses the thermostat's target as the measured room temperature. One readable mapped climate is suggested when unambiguous; two possible readings require an explicit choice. Device bounds and reported target steps are checked directly. New setup suggests compatible comfort/setback defaults without changing device settings or overwriting saved targets.

A single available hourly `weather.*` entity is selected during new setup. The room screen identifies the weather source; change it under **Advanced → Weather and room estimates**. HA's read-only `weather.get_forecasts` action supplies hourly temperatures. Source `fetched_at`, or otherwise the weather entity's `last_reported`, anchors freshness; querying again does not renew that source timestamp. The report time is a fallback and cannot independently prove provider freshness. An unavailable or stale selected HA forecast blocks fresh control instead of silently switching provider. Clear the weather selection to use Open-Meteo, initially at the HA location. No other weather integration's settings or credentials are changed.

## Room and limits

| Setting | Default / purpose |
| --- | --- |
| Latitude / longitude | Starts from the Home Assistant location; sent to Open-Meteo |
| Room area | `60 m²` |
| Heat loss | `50 W/m²` at the model's reference 20 °C temperature difference |
| Indoor temperature for advice | `19.5 °C`; used if no readable Celsius sensor exists |
| Comfort target | `20 °C` |
| Setback target | `16 °C` |
| Minimum / maximum | `12 °C` / `24 °C` |
| Indoor temperature entity | Optional for advice; required for control, Celsius only |
| Maximum indoor report age | `1800` seconds (30 minutes) |

Require `minimum <= setback <= comfort <= maximum`. Choose values that also fit the actual thermostats' temperature ranges and supported target step. A thermostat already outside your configured bounds prevents control; the integration does not silently clamp or override it.

Minimum/maximum room readings are supervisory cutoffs: reaching the ceiling or falling below the floor disarms optimization and releases owned setpoints to the original thermostat settings. They do not guarantee a room temperature and do not replace equipment frost/overheat protection.

## Heat sources

Enable **Heat pump** and/or **Gas/CV heating** for each room entry. At least one must remain enabled. Source names are arbitrary and do not identify a device API. Here, Gas/CV heating means space heating from a gas-fired central-heating system, not a domestic-hot-water tank.

| Setting | Default / purpose |
| --- | --- |
| Heat pump enabled / name | Enabled / `Heat pump` |
| Heat pump climate entity | Optional for advice; explicit `climate.*` mapping for control |
| Heat pump heat capacity | `4.5 kW` |
| COP correction | `100%` of the website's practical air-to-air COP curve |
| Gas/CV heating enabled / name | Enabled / `Gas/CV heating` |
| Gas/CV heating climate entity | Optional for advice; separate `climate.*` mapping for control |
| Gas/CV heating efficiency | Fraction `0.90` means 90% |
| Gas energy content | `9.77 kWh/m³` |
| Minimum source dwell | `0` seconds (disabled); existing saved values are retained |

All enabled sources need distinct supported climate mappings for control. Reusing an entity across entries is rejected. Devices must report support for Heat and Off, a single Celsius temperature target, and valid temperature ranges. An Off device does not need to expose its hidden target. Devices that require scripts, raw switches, dual setpoint ranges, or Fahrenheit are outside this release.

Map only thermostats whose scope matches the configured room or zone. A central Gas/CV heating thermostat can affect other rooms; this integration cannot infer that relationship or isolate those rooms for you.

### What the source metrics mean

| Metric | Short explanation / where to check |
| --- | --- |
| Thermal capacity (kW) | Useful heat output, not electrical input. Check heating output in the manufacturer's technical data at relevant outdoor conditions. It determines when the plan suggests gas support |
| COP | Useful heat divided by electrical energy. The integration estimates it from outdoor temperature; it is not a measured device value |
| COP correction (%) | `100` keeps the website's estimated curve; `90` reduces it by 10%. Use measured performance or suitable technical data to tune the estimate |
| Gas/CV heating efficiency | Fraction of gas energy delivered as useful heat. `0.90` means 90%. Verify the basis in your equipment documentation; do not enter `90` into a fraction field |
| Gas energy (kWh/m³) | Energy in a cubic metre of supplied gas. Check supplier/calorific-value information; it can vary by gas supply and accounting basis |
| Minimum source dwell | `0` disables the delay. A positive value sets the minimum time before another economic source selection. It does not delay safety stops, manual pause or new schedule temperatures |

The original website uses these examples, retained for context:

| Website example | Example inputs |
| --- | --- |
| Mitsubishi SCM40ZS-W heat pump/air conditioner | `4.5 kW` thermal capacity; `100%` COP correction |
| Intergas 28/24A Gas/CV heating | `0.90` (90%) efficiency; gas energy `9.77 kWh/m³` |

These are website assumptions, not specifications discovered from Home Assistant or verified for your installation. Check your own device's technical documentation and gas-supplier information before using the values. The model names do not select a device driver or change its controls.

## Weekly schedules

Open the schedule group during setup or **Configure**. Choose **Add a comfort period**, select one or more weekdays, pick its start/end times, and set the comfort temperature. Use **Edit a comfort period** or **Remove a comfort period** to maintain an existing period. Choose **Save schedule** to save the complete schedule. No JSON or YAML is entered.

For example, add three windows with the selectors:

| Weekdays | Start | End | Temperature |
| --- | --- | --- | --- |
| Monday–Friday | 06:30 | 09:00 | 20 °C |
| Monday–Friday | 17:00 | 22:30 | 20 °C |
| Saturday–Sunday | 08:00 | 23:00 | 20.5 °C |

Times are local to the Home Assistant timezone captured during initial setup. A window that ends earlier than it starts runs overnight, starting on the named weekdays. Overlapping windows, including Sunday/Monday overlaps, are rejected.

Outside all configured windows, the target is setback. Keeping no windows means a constant comfort target. Comfort windows must stay between the configured setback and maximum. DST schedules follow local wall time: a repeated hour repeats its applicable window; a nonexistent spring hour has no real-time slot. All forecast/control timestamps remain UTC-aware.

The plan has hourly price slots. Its current target is recomputed every minute, including a schedule starting at e.g. 06:30. Future slots display the target at their hour's start, so an hourly timeline cannot show every within-hour schedule boundary. The controller acts only on the newly recomputed current target.

## Dashboard

The integration includes the **Smart house heating** dashboard card. It is loaded automatically when the integration starts, separately from the configuration screens. After updating, restart Home Assistant and refresh the browser/app so it loads the new version.

Add the card entirely through Home Assistant's dashboard editor:

1. Open a dashboard and choose **Edit dashboard → Add card**.
2. Select **Smart house heating** in the community/custom card picker.
3. Use its visual editor to select the zone's **Forward plan** sensor and, optionally, a title.
4. Leave the control button hidden for advice only. Enable it only if you want to operate this zone's Autonomous heating control switch (previously Automatic heating control). A different zone's or raw heating-device switch is refused.
5. Save the card and dashboard.

No separate card download, resource editing, YAML or JSON is required. Existing dashboard contents are never changed automatically. For a wide website-style view, use the dashboard's layout settings to give the card more horizontal space. The card also reflows on mobile, and each hour can be selected to inspect its details.

### Planning

The default tab follows the website: a next-switch banner with an explanation, a continuous hourly source bar with time/day labels, outdoor temperatures and an upcoming-switch list. Heat pump (Airco) is blue, Gas/CV heating orange and Hybrid lime throughout. Dates and times use the zone's configured Home Assistant timezone; English and Dutch labels follow the frontend language.

A short plan is shown as partial coverage while waiting for the remaining published prices. Missing, stale or uncovered current data produces an unavailable state instead of old advice. The client also checks expiry when it stops receiving updates. Gas hours carried beyond a reported/published tariff are marked estimated.

These are recommended changes in the forecast cost plan, not queued or guaranteed heating-device commands. The card shows the actual controller state separately. Manual changes, source dwell, schedules, freshness and the existing thermostats remain authoritative. Opening the card or selecting an hour sends no heating command.

### Advanced metrics

Open **Advanced metrics** when you want the detail table. It groups current inputs, configured installation/source profiles and calculation assumptions, with each value's origin: reported, your input, profile value, calculated, estimated or unavailable. It includes prices, indoor/target and outdoor temperatures, COP, heat demand, area/heat loss, device models, thermal capacity, efficiency, gas energy content, price corrections and the relevant age limits. The values come from the same plan and configuration used by the integration; model names remain examples until you edit them for your installation.

Source characteristics, entity mappings, schedules and safety constraints are edited in **Settings → Devices & services → Smart house heating → Configure**, not in this read-only detail table. The dashboard's own visual editor controls only card presentation and its optional control button.

The Forward plan entity retains its timestamped `slots` and explained `switches` attributes for other dashboards. It also exposes whitelisted source profiles, current inputs, metric provenance, control status and expiry metadata. Large data attributes are excluded from normal recorder history.

## Test heating and room-reading timeout

Open Configure → Test heating. Pause autonomous control first, tick the explicit permission checkbox, and run the test. It accesses the submitted entities, checks room/device limits and exercises Heat/Off/temperature services with acknowledgement waits. Results name the entity, the failing action and suggested fixes, including unavailable devices, unsupported modes/ranges/steps, competing automations and pending restoration. A saved integration is required for recovery records. Prices are inspected but an economic forecast is not required for this bounded device test.

Under Heating mode, choose the room-timeout response: turn all sources off and pause (default), or stay autonomous on the last-known cheapest source. The latter requires a previously valid numeric reading and cheapest-source decision; other failures still stop it. The default age is 1800 seconds under Advanced → Control limits. Existing saved limits remain as configured.

The planning bar includes the previous two recorded advice hours alongside up to 24 future/current slots. The past is muted, missing history is hatched, and history is retained across reloads. It does not claim which equipment actually ran. Last-known plans remain visible after missing/stale economic inputs with a cached warning and blocked Enable; this display is separate from fresh current advice.
