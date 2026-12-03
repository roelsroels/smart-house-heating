import assert from "node:assert/strict";
import test from "node:test";

class ShadowStub {
  constructor() { this.innerHTML = ""; this.nodes = new Map(); }
  addEventListener() {}
  get firstChild() { return this.innerHTML ? {} : null; }
  querySelector(selector) {
    if (selector.startsWith('[data-key="')) {
      if (!this.nodes.has(selector)) this.nodes.set(selector, { value: "" });
      return this.nodes.get(selector);
    }
    return null;
  }
}
globalThis.HTMLElement = class {
  attachShadow() { this.shadowRoot = new ShadowStub(); return this.shadowRoot; }
  dispatchEvent(event) { this.lastEvent = event; return true; }
};
const registry = new Map();
globalThis.customElements = { get: (name) => registry.get(name), define: (name, value) => registry.set(name, value) };
globalThis.window = { customCards: [], confirm: () => { throw new Error("Control must not add an extra confirmation dialog"); } };
globalThis.document = { createElement: (name) => ({ localName: name }) };
if (!globalThis.CustomEvent) globalThis.CustomEvent = class { constructor(type, options) { this.type = type; Object.assign(this, options); } };

const {
  normalizePlan, currentTimePosition, buildSwitches, switchReason, escapeHTML, validateCardConfig,
  SmartHouseHeatingCard, SmartHouseHeatingCardEditor,
} = await import("../../custom_components/smart_house_heating/frontend/smart-house-heating-card.js");

function fixture(now = Date.now(), strategies = ["hp", "gas", "hp"]) {
  const start = Math.floor(now / 3600000) * 3600000;
  return {
    entity_id: "sensor.living_room_forward_plan", state: String(strategies.length),
    attributes: {
      schema_version: 1, status: strategies.length === 24 ? "ready" : "limited_missing_electricity",
      generated_at: new Date(now).toISOString(), data_valid_until: new Date(start + 3600000).toISOString(),
      source_names: { hp: "Heat pump (Airco)", gas: "Gas/CV heating" }, timezone: "Europe/Amsterdam",
      source_profiles: { hp: { capacity_kw: 4.5 } }, max_data_age_minutes: 60,
      control: { config_entry_id: "01M8YGHNVJYPG2C2TSPM3JCP67", mode: "autonomous", autonomous_confirmed: true, readiness: { ready: true, issues: [], warnings: [], checked_at: new Date(now).toISOString(), expires_at: new Date(now + 60000).toISOString() }, entity_id: "switch.living_room_automatic_heating_control", status: "advisory", armed: false, recovery_pending: false },
      slots: strategies.map((strategy, index) => ({
        start: new Date(start + index * 3600000).toISOString(), end: new Date(start + (index + 1) * 3600000).toISOString(),
        strategy, electricity_price: [0.20, 0.90, 0.30][index % 3], gas_price: 1.20,
        outside_temperature: 8, target_temperature: 20, heat_demand_kw: 2, hp_heat_price: 0.05, gas_heat_price: 0.13,
        hp_hourly_cost: 0.1, gas_hourly_cost: 0.26, cop: 4, gas_estimated: false,
      })),
      switches: [], advanced_metrics: [],
    },
  };
}

test("registers the actual card and visual editor once, with type-free HA stub config", () => {
  assert.equal(registry.get("smart-house-heating-card"), SmartHouseHeatingCard);
  assert.equal(registry.get("smart-house-heating-card-editor"), SmartHouseHeatingCardEditor);
  assert.equal(window.customCards.length, 1);
  assert.equal(window.customCards[0].type, "smart-house-heating-card");
  const entity = fixture();
  const stub = SmartHouseHeatingCard.getStubConfig({ states: { [entity.entity_id]: entity } });
  assert.deepEqual(stub, { entity: entity.entity_id, show_control: false });
  assert.equal("type" in stub, false);
  assert.equal(SmartHouseHeatingCard.getConfigElement().localName, "smart-house-heating-card-editor");
});

test("accepts only covered, current, uniquely contiguous hourly slots", () => {
  const now = Date.parse("2026-12-02T15:22:00Z"), entity = fixture(now);
  assert.equal(normalizePlan(entity, now).valid, true);
  const original = structuredClone(entity);
  for (const mutate of [
    (value) => { value.attributes.slots[1].start = value.attributes.slots[0].start; },
    (value) => { value.attributes.slots[1].start = "2026-12-02T17:00:00Z"; },
    (value) => { value.attributes.slots[0].end = "2026-12-02T15:30:00Z"; },
    (value) => { value.attributes.slots[1].strategy = "unavailable"; },
    (value) => { value.attributes.slots[0].start = "2026-12-02T15:00:00"; },
    (value) => { value.attributes.slots = Array(25).fill(value.attributes.slots[0]); },
  ]) {
    const changed = structuredClone(original); mutate(changed);
    assert.equal(normalizePlan(changed, now).valid, false);
  }
});

test("ages out without a Home Assistant push, including the first hour boundary", () => {
  const now = Date.parse("2026-12-02T15:22:00Z"), entity = fixture(now);
  assert.equal(normalizePlan(entity, Date.parse("2026-12-02T16:00:00Z")).reason, "stale_plan");
  entity.attributes.data_valid_until = "2026-12-02T15:25:00Z";
  assert.equal(normalizePlan(entity, now + 4 * 60000).valid, false);
  delete entity.attributes.data_valid_until;
  entity.attributes.generated_at = "2026-12-02T13:00:00Z";
  assert.equal(normalizePlan(entity, now).reason, "stale_plan");
  entity.attributes.generated_at = "2026-12-02T15:28:00Z";
  assert.equal(normalizePlan(entity, now).valid, false);
});

test("missing, unavailable and backend-stale inputs never display a valid plan", () => {
  const now = Date.now();
  assert.equal(normalizePlan(null, now).reason, "missing_entity");
  for (const status of ["stale_prices", "stale_weather", "missing_electricity", "missing_gas", "missing_weather"]) {
    const entity = fixture(now); entity.attributes.status = status;
    assert.equal(normalizePlan(entity, now).valid, false);
  }
  for (const state of ["unknown", "unavailable"]) {
    const entity = fixture(now); entity.state = state;
    assert.equal(normalizePlan(entity, now).valid, false);
  }
});

test("published tomorrow expands from a limited plan to exactly 24 slots", () => {
  const now = Date.now();
  assert.equal(normalizePlan(fixture(now, Array(5).fill("hp")), now).slots.length, 5);
  const tomorrow = fixture(now, Array(24).fill("hp"));
  assert.equal(normalizePlan(tomorrow, now).slots.length, 24);
});

test("UTC slot coverage stays contiguous over both DST transitions", () => {
  for (const date of ["2026-03-29T00:15:00Z", "2026-10-25T00:15:00Z"]) {
    const now = Date.parse(date), entity = fixture(now, Array(24).fill("hp"));
    const model = normalizePlan(entity, now);
    assert.equal(model.valid, true);
    assert.equal(model.slots.at(-1)._end - model.slots[0]._start, 24 * 3600000);
  }
});

test("switch list and horizontal bar derive from identical source transitions", () => {
  const entity = fixture(Date.now(), ["hp", "hp", "gas", "gas", "hybrid", "hp"]);
  const events = buildSwitches(entity.attributes.slots);
  assert.deepEqual(events.map((event) => [event.from, event.to]), [["hp", "gas"], ["gas", "hybrid"], ["hybrid", "hp"]]);
  assert.deepEqual(events.map((event) => event.at), [2, 4, 5].map((index) => entity.attributes.slots[index].start));
});

test("switch reasons explain capacity, ties and actual price direction", () => {
  const names = { hp: "Airco", gas: "Gas/CV heating" };
  const event = { to: "gas", electricity_price: 0.8, outside_temperature: 8, electricity_trend: "falling" };
  assert.doesNotMatch(switchReason(event, names), /rises/);
  assert.match(switchReason({ ...event, electricity_trend: "rising" }, names), /rises to/);
  assert.match(switchReason({ ...event, reason_key: "cost_tie" }, names), /costs are equal/);
  assert.match(switchReason({ to: "hybrid", heat_demand_kw: 6 }, names, "en", 4.5), /6 kW.*4.5 kW/);
  assert.match(switchReason({ to: "hp", electricity_price: 0.2, outside_temperature: 8 }, names, "nl"), /Airco.*lagere geschatte/);
  const slots = fixture().attributes.slots;
  slots[1].electricity_price = slots[0].electricity_price;
  assert.equal(buildSwitches(slots)[0].electricity_trend, "unchanged");
});

test("negative electricity prices remain a price, not a reason to raise targets", () => {
  const entity = fixture(); entity.attributes.slots[0].electricity_price = -0.15;
  const model = normalizePlan(entity);
  assert.equal(model.valid, true);
  assert.equal(model.slots[0].electricity_price, -0.15);
  assert.equal(model.slots[0].target_temperature, 20);
});

test("profile and metric text is escaped; unsafe raw values cannot create HTML", () => {
  assert.equal(escapeHTML('<img src=x onerror="bad()">'), "&lt;img src=x onerror=&quot;bad()&quot;&gt;");
  const entity = fixture();
  entity.attributes.source_names.hp = '<img src=x onerror="bad()">';
  entity.attributes.zone_name = '<script>alert(1)</script>';
  entity.attributes.advanced_metrics = [{ key: "heat_pump_model", value: '<svg onload="bad()">', origin: "profile", section: "source_profiles" }];
  const card = new SmartHouseHeatingCard(); card.setConfig({ entity: entity.entity_id });
  card.hass = { language: "en", states: { [entity.entity_id]: entity } };
  assert.doesNotMatch(card.shadowRoot.innerHTML, /<img|<script>alert/);
  assert.match(card.shadowRoot.innerHTML, /&lt;img/);
  card._tab = "advanced"; card._render();
  assert.doesNotMatch(card.shadowRoot.innerHTML, /<svg onload/);
  assert.match(card.shadowRoot.innerHTML, /&lt;svg/);
});

test("Planning defaults to the screenshot layout, with metrics hidden behind their tab", () => {
  const entity = fixture();
  entity.attributes.advanced_metrics = [{ key: "cop", value: 4.883, origin: "calculated", section: "current_inputs" }];
  const card = new SmartHouseHeatingCard(); card.setConfig({ entity: entity.entity_id });
  card.hass = { language: "en", states: { [entity.entity_id]: entity } };
  assert.match(card.shadowRoot.innerHTML, /Next switch in the plan/);
  assert.match(card.shadowRoot.innerHTML, /The smartest strategy per hour/);
  assert.doesNotMatch(card.shadowRoot.innerHTML, /4\.883/);
  assert.doesNotMatch(card.shadowRoot.innerHTML, /data-action="control"/);
  card._tab = "advanced"; card._render();
  assert.match(card.shadowRoot.innerHTML, /4\.883/);
  assert.match(card.shadowRoot.innerHTML, /Inputs and assumptions/);
});

test("advanced metrics preserve percentages, weather coordinates and provenance", () => {
  const entity = fixture();
  entity.attributes.advanced_metrics = [
    { key: "boiler_efficiency", value: 90, unit: "%", origin: "profile", section: "source_profiles" },
    { key: "weather_location", value: { provider: "Open-Meteo", latitude: 52.3676, longitude: 4.9041 }, origin: "profile", section: "source_profiles" },
    { key: "hp_hourly_cost", value: 0.18, unit: "EUR/h", origin: "calculated", section: "current_inputs" },
  ];
  const card = new SmartHouseHeatingCard(); card.setConfig({ entity: entity.entity_id });
  card.hass = { language: "en", states: { [entity.entity_id]: entity } }; card._tab = "advanced"; card._render();
  assert.match(card.shadowRoot.innerHTML, /90%/);
  assert.doesNotMatch(card.shadowRoot.innerHTML, /9000%|\[object Object\]/);
  assert.match(card.shadowRoot.innerHTML, /52\.3676, 4\.9041/);
  assert.match(card.shadowRoot.innerHTML, /Estimated heat pump \/ hybrid hourly cost/);
  assert.match(card.shadowRoot.innerHTML, /Calculated/);
});

test("stale advanced metrics keep settings but mask old live/calculated estimates", () => {
  const entity = fixture(); entity.attributes.status = "stale_prices";
  entity.attributes.advanced_metrics = [
    { key: "cop", value: 4.883, origin: "calculated", section: "current_inputs" },
    { key: "heat_pump_capacity_kw", value: 4.5, unit: "kW", origin: "profile", section: "source_profiles" },
  ];
  const card = new SmartHouseHeatingCard(); card.setConfig({ entity: entity.entity_id });
  card.hass = { language: "en", states: { [entity.entity_id]: entity } }; card._tab = "advanced"; card._render();
  assert.doesNotMatch(card.shadowRoot.innerHTML, /4\.883/);
  assert.match(card.shadowRoot.innerHTML, /4\.5 kW/);
});

test("config validation rejects non-sensor plans, raw climate actions and wrong types", () => {
  assert.equal(validateCardConfig({ entity: "sensor.plan" }).show_control, false);
  for (const config of [null, { entity: "climate.hp" }, { entity: "sensor.bad id" }, { entity: "sensor.plan", control_entity: "climate.hp" }, { entity: "sensor.plan", show_control: "yes" }, { entity: "sensor.plan", title: {} }]) assert.throws(() => validateCardConfig(config));
});

function controlCard({ plan = fixture(), id = "switch.living_room_automatic_heating_control", controlState = "off", show = true } = {}) {
  const calls = [];
  const card = new SmartHouseHeatingCard(); card.setConfig({ entity: plan.entity_id, show_control: show, control_entity: id });
  card.hass = { language: "en", states: { [plan.entity_id]: plan, [id]: { state: controlState, attributes: {} } }, callService: async (...args) => { calls.push(args); } };
  return { card, calls, plan };
}

test("rendering and editing never enable control or issue a device command", () => {
  const { card, calls } = controlCard(); card._render(); card._tab = "advanced"; card._render();
  assert.deepEqual(calls, []);
});

test("only an explicit click may call the plan-linked controller switch", async () => {
  const { card, calls } = controlCard(); await card._toggleControl();
  assert.deepEqual(calls, [["switch", "turn_on", { entity_id: "switch.living_room_automatic_heating_control" }]]);
});

test("autonomous permissions are visible and advice or missing consent cannot enable control", async () => {
  const { card, calls, plan } = controlCard();
  assert.match(card.shadowRoot.innerHTML, /may turn mapped heaters on\/off/);
  plan.attributes.control.autonomous_confirmed = false;
  await card._toggleControl();
  assert.deepEqual(calls, []);
  plan.attributes.control.mode = "advice";
  card._render();
  assert.match(card.shadowRoot.innerHTML, /Advice only\. Choose Autonomous heating under Configure → Heating mode/);
  await card._toggleControl();
  assert.deepEqual(calls, []);
});

test("an arbitrary switch cannot bypass the integration controller", async () => {
  const { card, calls } = controlCard({ id: "switch.raw_heater_relay" });
  assert.equal(card._controlId(), null); await card._toggleControl(); assert.deepEqual(calls, []);
});

test("a missing authoritative link or unavailable switch disables actions", async () => {
  const plan = fixture(); delete plan.attributes.control.entity_id;
  for (const options of [{ plan }, { controlState: "unavailable" }, { show: false }]) {
    const { card, calls } = controlCard(options); await card._toggleControl(); assert.deepEqual(calls, []);
  }
});

test("enable rechecks expiry at click time, while pause remains available", async () => {
  const expired = fixture(); expired.attributes.data_valid_until = new Date(Date.now() - 1).toISOString();
  const enable = controlCard({ plan: expired }); await enable.card._toggleControl(); assert.deepEqual(enable.calls, []);
  const pause = controlCard({ plan: expired, controlState: "on" }); await pause.card._toggleControl();
  assert.deepEqual(pause.calls, [["switch", "turn_off", { entity_id: "switch.living_room_automatic_heating_control" }]]);
});

test("failed actions preserve control state and show an actionable error", async () => {
  const { card } = controlCard();
  card.hass.callService = async () => { throw new Error("offline"); };
  await card._toggleControl(); assert.match(card._error, /control action failed/); assert.equal(card._busy, false);
});

test("unrelated Home Assistant state updates preserve an in-progress editor field", () => {
  const plan = fixture();
  const editor = new SmartHouseHeatingCardEditor(); editor.setConfig({ entity: plan.entity_id });
  editor.hass = { language: "en", states: { [plan.entity_id]: plan } };
  let renders = 0;
  const render = editor._render.bind(editor); editor._render = () => { renders += 1; render(); };
  editor.hass = { language: "en", states: { [plan.entity_id]: { ...plan, last_updated: "later" }, "light.unrelated": { state: "on" } } };
  assert.equal(renders, 0);
  editor.hass = { language: "nl", states: { [plan.entity_id]: plan } };
  assert.equal(renders, 1);
});

test("all current input rows become unavailable after expiry, including the target", () => {
  const entity = fixture(); entity.attributes.status = "stale_prices";
  entity.attributes.advanced_metrics = [{ key: "target_temperature", value: 20, unit: "°C", origin: "input", section: "current_inputs" }];
  const card = new SmartHouseHeatingCard(); card.setConfig({ entity: entity.entity_id });
  card.hass = { states: { [entity.entity_id]: entity } }; card._tab = "advanced"; card._render();
  assert.doesNotMatch(card.shadowRoot.innerHTML, /20 °C/);
  assert.match(card.shadowRoot.innerHTML, /origin unavailable/);
});

test("limited plans explain their actual missing data rather than always tomorrow prices", () => {
  const entity = fixture();
  const card = new SmartHouseHeatingCard(); card.setConfig({ entity: entity.entity_id });
  entity.attributes.status = "limited_missing_gas"; card.hass = { states: { [entity.entity_id]: entity } };
  assert.match(card.shadowRoot.innerHTML, /known gas-tariff age limit/);
  assert.doesNotMatch(card.shadowRoot.innerHTML, /plan grows when tomorrow/);
  entity.attributes.status = "limited_missing_weather"; card._render();
  assert.match(card.shadowRoot.innerHTML, /outdoor forecast ends/);
});

test("visual editor emits composed configuration changes without heating actions", () => {
  const editor = new SmartHouseHeatingCardEditor(); editor.setConfig({ type: "custom:smart-house-heating-card", entity: "sensor.plan" });
  editor._change({ target: { dataset: { key: "show_control" }, checked: true } });
  assert.equal(editor.lastEvent.type, "config-changed");
  assert.equal(editor.lastEvent.bubbles, true); assert.equal(editor.lastEvent.composed, true);
  assert.equal(editor.lastEvent.detail.config.show_control, true);
  assert.equal(editor.lastEvent.detail.config.type, "custom:smart-house-heating-card");
});

test("the freshness timer is independent of state pushes and cleaned up on removal", () => {
  const oldSet = globalThis.setInterval, oldClear = globalThis.clearInterval;
  let interval, callback, cleared;
  globalThis.setInterval = (handler, ms) => { callback = handler; interval = ms; return 42; };
  globalThis.clearInterval = (value) => { cleared = value; };
  try {
    const card = new SmartHouseHeatingCard(); let renders = 0; card._render = () => { renders += 1; };
    card.connectedCallback(); assert.equal(interval, 30000); callback(); assert.equal(renders, 2);
    card.disconnectedCallback(); assert.equal(cleared, 42);
  } finally { globalThis.setInterval = oldSet; globalThis.clearInterval = oldClear; }
});

test("a valid advice plan cannot enable control with unresolved readiness blockers", async () => {
  const plan = fixture();
  plan.attributes.control.readiness = {
    ready: false, checked_at: new Date().toISOString(), expires_at: new Date(Date.now() + 60000).toISOString(),
    issues: [{ message: "Airco minimum 18°C conflicts with the 16°C setback" }, { message: "Nest is off" }, { message: "Room temperature exceeds the 300-second age limit" }],
    warnings: ["Central thermostat affects other rooms"], schedule_summary: "20°C weekdays 08:00–22:00; 16°C overnight and all weekend",
  };
  const { card, calls } = controlCard({ plan });
  assert.equal(normalizePlan(plan).valid, true);
  assert.match(card.shadowRoot.innerHTML, /data-action="control"[^>]*disabled/);
  for (const text of ["Airco minimum", "Nest is off", "300-second age limit", "other rooms", "all weekend"]) assert.ok(card.shadowRoot.innerHTML.includes(text));
  await card._toggleControl();
  assert.deepEqual(calls, []);
  assert.match(card.shadowRoot.innerHTML, /class="timeline-scroll"/);
});

test("missing, expired, malformed or contradictory readiness never permits Enable", async () => {
  for (const change of [
    (attrs) => { delete attrs.control.readiness; },
    (attrs) => { attrs.control.readiness.expires_at = new Date(Date.now()-1).toISOString(); },
    (attrs) => { attrs.control.readiness.expires_at = "garbage"; },
    (attrs) => { attrs.control.readiness.checked_at = new Date(Date.now()+60000).toISOString(); },
    (attrs) => { attrs.control.readiness.issues = [{ message: "Blocked" }]; },
  ]) {
    const plan = fixture(); change(plan.attributes);
    const { card, calls } = controlCard({ plan });
    await card._toggleControl(); assert.deepEqual(calls, []);
    const pause = controlCard({ plan, controlState: "on" });
    await pause.card._toggleControl(); assert.equal(pause.calls[0][1], "turn_off");
  }
});

test("advanced input checks show fetch and report timestamps separately and escape source text", () => {
  const plan = fixture();
  plan.attributes.input_validation = { value: ".25", unit: "EUR/kWh", fetched_at: "2026-12-02T13:00:00Z", last_reported: "2026-12-02T15:00:00Z", age_seconds: 7200, fields: ["today", "tomorrow"], coverage: { hours: 24 }, issues: ["<img onerror=alert(1)>"], warnings: ["Fresh HA reporting does not prove a new fetch"] };
  const { card, calls } = controlCard({ plan }); card._tab = "advanced"; card._render();
  assert.match(card.shadowRoot.innerHTML, /Source fetched/); assert.match(card.shadowRoot.innerHTML, /HA reported/);
  assert.match(card.shadowRoot.innerHTML, /13:00:00Z/); assert.match(card.shadowRoot.innerHTML, /15:00:00Z/);
  assert.match(card.shadowRoot.innerHTML, /today, tomorrow/); assert.doesNotMatch(card.shadowRoot.innerHTML, /<img/);
  assert.deepEqual(calls, []);
});

test("planning differentiates a gap today from unpublished tomorrow", () => {
  const plan = fixture(); const { card } = controlCard({ plan });
  plan.attributes.input_validation = { coverage: { hours: 3, status: "gap_today" } }; card._render();
  assert.match(card.shadowRoot.innerHTML, /gap in today's prices/); assert.doesNotMatch(card.shadowRoot.innerHTML, /plan grows when tomorrow/);
  plan.attributes.input_validation.coverage.status = "tomorrow_not_published"; card._render();
  assert.match(card.shadowRoot.innerHTML, /Tomorrow's prices are not published yet/);
});


test("current-time position follows elapsed coverage through DST and excludes uncovered times", () => {
  const slots = [{ start: "2026-10-25T02:00:00+02:00", end: "2026-10-25T03:00:00+01:00" }];
  assert.equal(currentTimePosition(slots, Date.parse("2026-10-25T02:30:00+02:00")), 25);
  assert.equal(currentTimePosition(slots, Date.parse("2026-10-25T02:30:00+01:00")), 75);
  assert.equal(currentTimePosition(slots, Date.parse(slots[0].start)), 0);
  assert.equal(currentTimePosition(slots, Date.parse(slots[0].end)), null);
  assert.equal(currentTimePosition(slots, Date.parse(slots[0].start) - 1), null);
  assert.equal(currentTimePosition([], Date.now()), null);
});

test("Now marker moves without HA updates, uses local time and disappears with an expired plan", () => {
  const originalNow = Date.now;
  let now = Date.parse("2026-12-03T08:45:00Z");
  Date.now = () => now;
  try {
    const plan = fixture(now, Array(24).fill("hp"));
    const { card, calls } = controlCard({ plan });
    assert.match(card.shadowRoot.innerHTML, /--now-position:10\.576923%/);
    assert.match(card.shadowRoot.innerHTML, /Now 09:45/);
    assert.match(card.shadowRoot.innerHTML, /datetime="2026-12-03T08:45:00\.000Z"/);
    now += 30000; card._render();
    assert.match(card.shadowRoot.innerHTML, /--now-position:10\.608974%/);
    card.hass = { ...card.hass, language: "nl" };
    assert.match(card.shadowRoot.innerHTML, /Nu 09:45/);
    assert.deepEqual(calls, []);
    const short = controlCard({ plan: fixture(now, ["hp"]) });
    assert.match(short.card.shadowRoot.innerHTML, /class="now-marker at-end"/);
    now = Date.parse("2026-12-03T09:00:00Z"); card._render();
    assert.doesNotMatch(card.shadowRoot.innerHTML, /class="now-marker"/);
  } finally { Date.now = originalNow; }
});

test("Enable in Advice redirects to configuration without any heating command", async () => {
  const {card,calls,plan}=controlCard();
  plan.attributes.control.mode="advice";
  plan.attributes.control.autonomous_confirmed=false;
  const routes=[];
  window.history={pushState:(_state,_title,path)=>routes.push(path)};
  window.dispatchEvent=()=>true;
  try {
    card._render();
    assert.doesNotMatch(card.shadowRoot.innerHTML.match(/<button class="control-button[^>]*>/)[0],/disabled/);
    await card._toggleControl();
    assert.deepEqual(routes,["/config/integrations/integration/smart_house_heating"]);
    assert.deepEqual(calls,[]);
  } finally {delete window.history;delete window.dispatchEvent;}
});

test("history adds two actual past advice slots and cached advice never authorizes control", async () => {
  const now=Date.now(),plan=fixture(now,Array(24).fill("hp"));
  const first=Date.parse(plan.attributes.slots[0].start);
  plan.attributes.history=[2,1].map(offset=>({...plan.attributes.slots[0],start:new Date(first-offset*3600000).toISOString(),end:new Date(first-(offset-1)*3600000).toISOString(),strategy:"gas"}));
  const {card,calls}=controlCard({plan});
  assert.match(card.shadowRoot.innerHTML,/data-hour="-2"/);
  assert.match(card.shadowRoot.innerHTML,/data-hour="-1"/);
  assert.equal((card.shadowRoot.innerHTML.match(/class="hour gas historical/g)||[]).length,2);
  plan.attributes.advisory_slots=structuredClone(plan.attributes.slots);
  plan.attributes.status="missing_gas";
  plan.attributes.slots=[];
  card._render();
  assert.match(card.shadowRoot.innerHTML,/Last-known advice/);
  assert.match(card.shadowRoot.innerHTML,/The smartest strategy per hour/);
  await card._toggleControl();
  assert.deepEqual(calls,[]);
});
