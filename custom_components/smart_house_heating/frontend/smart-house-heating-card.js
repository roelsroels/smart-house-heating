/** Smart house heating: a local, dependency-free Home Assistant dashboard card. */

const STRATEGIES = new Set(["hp", "gas", "hybrid"]);
const HOUR = 3600000;
const CONFIG_KEYS = new Set(["type", "entity", "title", "show_control", "control_entity"]);
const TEXT = {
  en: {
    readiness: "Control readiness", ready: "Ready for control", blocked: "Control blocked · advice remains available", readinessExpired: "Waiting for a fresh control-readiness check.",
    warnings: "Warnings and weekly schedule", mapping: "Live input checks", gap_today: "There is a gap in today's prices.", forecast_gap: "There is a gap in the published future prices.", tomorrow_not_published: "Tomorrow's prices are not published yet.", readyCoverage: "24 hours of electricity prices available.",
    fetched: "Source fetched", reported: "HA reported", age: "Data age (seconds)", fields: "Forecast fields", usable: "Usable hours", basis: "Freshness basis", schedule: "Full weekly schedule",
    cached: "Last-known advice — current inputs are unavailable. These prices and estimates are not a live recommendation; control stays blocked.",
    history: "2 hours of previous advice", noHistory: "No recorded advice", fallback: "Room reading timed out · last-known cheapest source", configureFirst: "Open Configure → Heating mode and enable Autonomous heating first.",
    adviceSetup: "Advice only. Choose Autonomous heating under Configure → Heating mode when you want the integration to manage heating.",
    autonomousNotice: "Autonomous mode may turn mapped heaters on/off and change their targets to follow the plan. Central Gas/CV heating may affect other rooms. Manual changes pause control.",
    now: "Now",
    planning: "Planning", advanced: "Advanced metrics", eyebrow: "Heating plan",
    heading: "The smartest strategy per hour", next: "Next switch in the plan",
    switchTo: "switch to", to: "To", noSwitch: "No source change expected",
    continue: "Continue with", noSwitchReason: "This remains the recommended source within the available plan.",
    advice: "Advice only · automatic control off", controlled: "Autonomous heating enabled",
    dwell: "Automatic control · holding the current source for minimum dwell",
    recovery: "Control paused · setpoint recovery pending", paused: "Automatic control paused",
    planned: "Source changes below are forecast recommendations, not queued device commands.",
    ahead: "hours ahead", limited: "of 24 hours available", awaiting: "The plan grows when tomorrow’s prices are published.",
    gasLimited: "The plan stops at the known gas-tariff age limit. Waiting for a newer gas tariff.",
    weatherLimited: "The plan stops where the available outdoor forecast ends.",
    published: "Published electricity prices and outdoor forecast. Carried gas tariffs are marked estimated.",
    estimatedGas: "Gas tariff carried forward · estimated", selected: "Selected hour", electricity: "Electricity",
    gas: "Gas", outdoor: "Outdoors", target: "Target", choose: "Select an hour for its prices and target.",
    hp: "Heat pump (Airco)", cv: "Gas/CV heating", hybrid: "Hybrid",
    invalid: "No current plan available", missingEntity: "Choose the integration’s Forward plan sensor in the card settings.",
    stale: "The plan is outdated. Waiting for fresh prices, weather and room data.",
    missing: "Waiting for complete current-hour prices and weather. Unknown electricity hours are never filled in.",
    advancedHeading: "Inputs and assumptions", advancedIntro: "Current inputs, configured profiles and calculated estimates.",
    variable: "Variable", value: "Current value", origin: "Origin", current_inputs: "Current inputs",
    source_profiles: "Heating source profiles", assumptions: "Assumptions and safety limits",
    live: "Current", input: "Your input", calculated: "Calculated", estimated: "Estimated", profile: "Profile", unavailable: "Unavailable",
    noMetrics: "Advanced metrics will appear when the integration provides current inputs.",
    controlOn: "Enable autonomous heating", controlOff: "Pause automatic control", controlError: "The control action failed. Check the integration’s control status.",
    controlMismatch: "The selected switch does not belong to this plan. Select the integration’s own automatic-control switch.",
    disabled: "Disabled", enabled: "Enabled", modelHelp: "Example profile. Check your device documentation and installer’s figures.",
    planSensor: "Forward plan sensor", title: "Title (optional)", showControl: "Show the automatic-control switch",
    controlEntity: "Automatic-control switch", editorHelp: "All heating configuration stays under Settings → Devices & services → Smart house heating → Configure.",
    selectSensor: "Select a Forward plan sensor", selectControl: "Use the linked integration switch", editorMissing: "No Smart house heating plan sensor is available yet.",
    gasReason: "At {price} per kWh electricity, {name} has the lower estimated heating cost.",
    risingReason: "Electricity rises to {price} per kWh; {name} becomes the lower-cost recommendation.",
    hpReason: "At {price} per kWh electricity and {temperature} outdoors, {name} has the lower estimated heating cost.",
    hybridReason: "Estimated heat demand is {demand} kW, above the heat pump’s {capacity} kW capacity; Gas/CV heating provides support.",
    hybridUnknown: "Estimated demand exceeds heat-pump capacity; the plan recommends using both heating sources.",
    tieReason: "Estimated heating costs are equal; the plan selects Gas/CV heating.",
    metricHelp: "The performance values are estimates. Check equipment documentation, installer figures and your energy contract.",
  },
  nl: {
    readiness: "Gereedheid voor regeling", ready: "Gereed voor regeling", blocked: "Regeling geblokkeerd · advies blijft beschikbaar", readinessExpired: "Wachten op een actuele controle voor regeling.",
    warnings: "Waarschuwingen en weekschema", mapping: "Controle actuele invoer", gap_today: "Er ontbreken prijzen in de planning van vandaag.", forecast_gap: "Er ontbreken gepubliceerde toekomstige prijzen.", tomorrow_not_published: "De prijzen voor morgen zijn nog niet gepubliceerd.", readyCoverage: "24 uur aan stroomprijzen beschikbaar.",
    fetched: "Opgehaald door bron", reported: "Gemeld door HA", age: "Ouderdom gegevens (seconden)", fields: "Prognosevelden", usable: "Bruikbare uren", basis: "Basis voor ouderdom", schedule: "Volledig weekschema",
    cached: "Laatst bekende advies — actuele invoer ontbreekt. Deze prijzen en schattingen zijn geen actueel advies; regeling blijft geblokkeerd.",
    history: "2 uur eerder advies", noHistory: "Geen advies opgeslagen", fallback: "Kamermeting verlopen · laatst bekende voordeligste bron", configureFirst: "Open Configureren → Verwarmingsmodus en kies eerst Autonome regeling.",
    adviceSetup: "Alleen advies. Kies Autonome regeling onder Configureren → Verwarmingsmodus wanneer de integratie de verwarming mag beheren.",
    autonomousNotice: "Autonome regeling mag gekoppelde verwarmingen aan/uit zetten en doeltemperaturen aanpassen volgens de planning. Centrale Gas/CV heating kan andere kamers beïnvloeden. Handmatige wijzigingen pauzeren de regeling.",
    now: "Nu",
    planning: "Planning", advanced: "Geavanceerde meetwaarden", eyebrow: "Verwarmingsplanning",
    heading: "De slimste strategie per uur", next: "Volgend schakelmoment in het plan",
    switchTo: "overschakelen op", to: "Naar", noSwitch: "Geen wissel verwacht",
    continue: "Blijf op", noSwitchReason: "Binnen de beschikbare planning blijft dit de aanbevolen warmtebron.",
    advice: "Alleen advies · automatische regeling uit", controlled: "Autonome verwarming ingeschakeld",
    dwell: "Automatische regeling · huidige bron blijft aan voor de minimale schakeltijd",
    recovery: "Regeling gepauzeerd · herstel van temperaturen in behandeling", paused: "Automatische regeling gepauzeerd",
    planned: "De schakelmomenten hieronder zijn voorspelde adviezen, geen ingeplande apparaatopdrachten.",
    ahead: "uur vooruit", limited: "van 24 uur beschikbaar", awaiting: "De planning groeit zodra de prijzen van morgen zijn gepubliceerd.",
    gasLimited: "De planning stopt bij de maximale ouderdom van het gastarief. Wacht op een nieuwer gastarief.",
    weatherLimited: "De planning stopt waar de beschikbare weersverwachting eindigt.",
    published: "Gepubliceerde stroomprijzen en weersverwachting. Doorgetrokken gastarieven zijn gemarkeerd als schatting.",
    estimatedGas: "Laatst bekend gastarief gebruikt · geschat", selected: "Geselecteerd uur", electricity: "Stroom",
    gas: "Gas", outdoor: "Buiten", target: "Doel", choose: "Kies een uur voor de prijzen en doeltemperatuur.",
    hp: "Warmtepomp (Airco)", cv: "Gas/CV heating", hybrid: "Hybride",
    invalid: "Nog geen actuele planning beschikbaar", missingEntity: "Kies de Forward plan-sensor van deze integratie in de kaartinstellingen.",
    stale: "De planning is verouderd. Wacht op actuele prijzen, weer- en kamergegevens.",
    missing: "Wacht op volledige prijzen en weer voor het huidige uur. Onbekende stroomuren worden nooit aangevuld.",
    advancedHeading: "Gebruikte variabelen en aannames", advancedIntro: "Actuele invoer, ingestelde profielen en berekende schattingen.",
    variable: "Variabele", value: "Huidige waarde", origin: "Herkomst", current_inputs: "Actuele invoer",
    source_profiles: "Verwarmingsprofielen", assumptions: "Aannames en veiligheidsgrenzen",
    live: "Actueel", input: "Jouw invoer", calculated: "Berekend", estimated: "Geschat", profile: "Profiel", unavailable: "Niet beschikbaar",
    noMetrics: "Geavanceerde meetwaarden verschijnen zodra de integratie actuele invoer levert.",
    controlOn: "Autonome verwarming inschakelen", controlOff: "Automatische regeling pauzeren", controlError: "De regelactie is mislukt. Controleer de regelstatus van de integratie.",
    controlMismatch: "De gekozen schakelaar hoort niet bij dit plan. Kies de eigen regelschakelaar van de integratie.",
    disabled: "Uitgeschakeld", enabled: "Ingeschakeld", modelHelp: "Voorbeeldprofiel. Controleer de apparaatdocumentatie en installatiegegevens.",
    planSensor: "Forward plan-sensor", title: "Titel (optioneel)", showControl: "Toon de schakelaar voor automatische regeling",
    controlEntity: "Schakelaar automatische regeling", editorHelp: "Alle verwarmingsinstellingen staan onder Instellingen → Apparaten & diensten → Smart house heating → Configureren.",
    selectSensor: "Kies een Forward plan-sensor", selectControl: "Gebruik de gekoppelde regelschakelaar", editorMissing: "Er is nog geen Smart house heating-plansensor beschikbaar.",
    gasReason: "Bij {price} per kWh stroom levert {name} de lagere geschatte verwarmingskosten.",
    risingReason: "De stroomprijs stijgt naar {price} per kWh; {name} wordt dan het voordeligere advies.",
    hpReason: "Bij {price} per kWh stroom en {temperature} buiten levert {name} de lagere geschatte verwarmingskosten.",
    hybridReason: "De geschatte warmtevraag is {demand} kW, boven het warmtepompvermogen van {capacity} kW; Gas/CV heating ondersteunt.",
    hybridUnknown: "De geschatte vraag is groter dan het warmtepompvermogen; het plan adviseert beide warmtebronnen te gebruiken.",
    tieReason: "De geschatte verwarmingskosten zijn gelijk; het plan kiest Gas/CV heating.",
    metricHelp: "De prestatiecijfers zijn schattingen. Controleer de apparaatdocumentatie, installatiegegevens en het energiecontract.",
  },
};

const METRICS = {
  electricity_price: ["Electricity price", "Elektriciteitsprijs"], gas_price: ["Gas price", "Gasprijs"],
  outside_temperature: ["Outdoor temperature", "Buitentemperatuur"], inside_temperature: ["Indoor temperature", "Binnentemperatuur"],
  target_temperature: ["Target temperature", "Doeltemperatuur"], plan_coverage_hours: ["Plan coverage", "Beschikbare planning"],
  boiler_efficiency: ["Gas/CV heating efficiency", "Rendement Gas/CV heating"], heat_loss_w_m2: ["Reference heat loss", "Referentiewarmteverlies"],
  cop: ["Estimated COP", "Geschatte COP"], heat_demand_kw: ["Estimated heat demand", "Geschatte warmtevraag"],
  hp_heat_price: ["Heat pump heat price", "Warmteprijs warmtepomp"], gas_heat_price: ["Gas/CV heat price", "Warmteprijs Gas/CV heating"],
  hp_hourly_cost: ["Estimated heat pump / hybrid hourly cost", "Geschatte uurkosten warmtepomp / hybride"], gas_hourly_cost: ["Estimated Gas/CV hourly cost", "Geschatte uurkosten Gas/CV heating"],
  break_even_electricity_price: ["Break-even electricity price", "Omslagpunt stroomprijs"], break_even_cop: ["Break-even COP", "Benodigde COP voor omslagpunt"],
  room_area_m2: ["Heated floor area", "Verwarmd oppervlak"], heat_pump_capacity_kw: ["Heat pump thermal capacity", "Thermisch vermogen warmtepomp"],
  cop_correction: ["COP correction", "COP-correctie"], heat_pump_model: ["Heat pump / Airco model", "Warmtepomp-/Aircomodel"],
  boiler_model: ["Gas/CV heating model", "Gas/CV heating-model"], gas_energy_kwh_m3: ["Gas energy content", "Energie-inhoud gas"],
  electricity_surcharge: ["Electricity correction", "Correctie stroomprijs"], gas_surcharge: ["Gas correction", "Correctie gasprijs"],
  heat_pump_enabled: ["Heat pump included", "Warmtepomp opgenomen"], boiler_enabled: ["Gas/CV heating included", "Gas/CV heating opgenomen"],
  min_temperature: ["Minimum room safety limit", "Minimale kamertemperatuurgrens"], max_temperature: ["Maximum room safety limit", "Maximale kamertemperatuurgrens"],
  setback_temperature: ["Setback temperature", "Verlaagde temperatuur"], max_data_age_minutes: ["Maximum electricity/weather age", "Maximale ouderdom stroom/weer"],
  max_gas_carry_hours: ["Maximum carried gas tariff age", "Maximale ouderdom doorgetrokken gastarief"],
  indoor_max_age_seconds: ["Maximum indoor reading age", "Maximale ouderdom kamermeting"], min_dwell_seconds: ["Minimum source dwell", "Minimale schakeltijd warmtebron"],
  prices_updated_at: ["Prices reported / retrieved", "Prijzen gemeld / opgehaald"], weather_updated_at: ["Weather retrieved", "Weer opgehaald"],
  weather_location: ["Weather location", "Weerlocatie"],
};

export function escapeHTML(value) {
  return String(value ?? "").replace(/[&<>"']/g, (character) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[character]);
}

function finite(value) { return typeof value === "number" && Number.isFinite(value); }
function langOf(hass) { return String(hass?.locale?.language || hass?.language || "en").startsWith("nl") ? "nl" : "en"; }
function dictionary(language) { return TEXT[language === "nl" ? "nl" : "en"]; }
function timestamp(value) { return typeof value === "string" && /(?:Z|[+-]\d\d:\d\d)$/.test(value) ? Date.parse(value) : NaN; }
function number(value, language, digits = 1) { return finite(value) ? new Intl.NumberFormat(language === "nl" ? "nl-NL" : "en-GB", { maximumFractionDigits: digits }).format(value) : "—"; }
function money(value, language) { return finite(value) ? new Intl.NumberFormat(language === "nl" ? "nl-NL" : "en-GB", { style: "currency", currency: "EUR", minimumFractionDigits: 3, maximumFractionDigits: 3 }).format(value) : "—"; }
function formatTime(value, language, timezone = "UTC", day = false) {
  try { return new Intl.DateTimeFormat(language === "nl" ? "nl-NL" : "en-GB", { timeZone: timezone, ...(day ? { weekday: "short" } : {}), hour: "2-digit", minute: "2-digit", hour12: false }).format(new Date(value)); }
  catch { return new Intl.DateTimeFormat("en-GB", { timeZone: "UTC", hour: "2-digit", minute: "2-digit", hour12: false }).format(new Date(value)); }
}
function sourceName(kind, names, language) { return String(names?.[kind] || dictionary(language)[kind === "hp" ? "hp" : kind === "gas" ? "cv" : "hybrid"]).slice(0, 200); }
function shortSourceName(kind, names, language) { const name = sourceName(kind, names, language); return kind === "hp" && /^(Heat pump|Warmtepomp)\s*\(Airco\)$/i.test(name) ? "Airco" : kind === "gas" && name === "Gas/CV heating" ? "Gas/CV" : name; }
function fill(template, values) { return template.replace(/\{([a-z]+)\}/g, (_, key) => String(values[key] ?? "—")); }

/** Fail closed: never present an old plan or a gap as a current recommendation. */
export function controlReady(attributes, now = Date.now()) {
  if (attributes?.control?.mode !== "autonomous" || attributes?.control?.autonomous_confirmed !== true) return false;
  const report = attributes?.control?.readiness;
  return report?.ready === true && Array.isArray(report.issues) && report.issues.length === 0
    && Number.isFinite(timestamp(report.checked_at)) && timestamp(report.checked_at) <= now + 5000
    && Number.isFinite(timestamp(report.expires_at)) && now < timestamp(report.expires_at);
}

export function normalizePlan(entity, now = Date.now()) {
  const attributes = entity?.attributes || {};
  const invalid = (reason) => ({ valid: false, reason, slots: [], attributes });
  if (!entity || entity.state === "unavailable" || entity.state === "unknown") return invalid("missing_entity");
  if (attributes.status !== "ready" && !String(attributes.status || "").startsWith("limited_")) return invalid(String(attributes.status || "missing_data"));
  const generated = timestamp(attributes.generated_at);
  const ageMinutes = finite(attributes.max_data_age_minutes) && attributes.max_data_age_minutes > 0 ? attributes.max_data_age_minutes : 60;
  if (!Number.isFinite(generated) || now - generated > ageMinutes * 60000 || generated - now > 300000) return invalid("stale_plan");
  if (attributes.data_valid_until && (!Number.isFinite(timestamp(attributes.data_valid_until)) || now >= timestamp(attributes.data_valid_until))) return invalid("stale_plan");
  if (!Array.isArray(attributes.slots) || !attributes.slots.length || attributes.slots.length > 24) return invalid("missing_data");
  const slots = [];
  for (const raw of attributes.slots) {
    if (!raw || typeof raw !== "object") return invalid("invalid_slots");
    const start = timestamp(raw.start), end = timestamp(raw.end);
    if (!Number.isFinite(start) || end - start !== HOUR || !STRATEGIES.has(raw.strategy)) return invalid("invalid_slots");
    if (slots.length && start !== slots.at(-1)._end) return invalid("invalid_slots");
    slots.push({ ...raw, _start: start, _end: end });
  }
  if (!(slots[0]._start <= now && now < slots[0]._end)) return invalid("stale_plan");
  return { valid: true, reason: attributes.status, slots, attributes };
}

/** Display cached advice explicitly; never use this to authorize control. */
export function advisoryDisplay(model, now = Date.now()) {
  if (model.valid) return model;
  const rows = model.attributes?.advisory_slots;
  if (!Array.isArray(rows) || rows.length > 24) return model;
  const slots = rows.filter(row => timestamp(row.end) > now).map(row => ({...row, _start: timestamp(row.start), _end: timestamp(row.end)}));
  if (!slots.length || !(slots[0]._start <= now && now < slots[0]._end)) return model;
  if (slots.some((row, i) => row._end - row._start !== HOUR || !STRATEGIES.has(row.strategy) || i && row._start !== slots[i-1]._end)) return model;
  return {...model, valid: true, cached: true, slots};
}

export function planningHistory(attributes, slots) {
  if (!slots.length) return [];
  const first = slots[0]._start ?? timestamp(slots[0].start);
  return [2,1].map(offset => {
    const start = first-offset*HOUR;
    const saved = Array.isArray(attributes.history) ? attributes.history.find(row => timestamp(row.start) === start && timestamp(row.end) === start+HOUR && STRATEGIES.has(row.strategy)) : null;
    return {...(saved || {strategy:"unknown"}), start:new Date(start).toISOString(), end:new Date(start+HOUR).toISOString(), _start:start, _end:start+HOUR, historical:true};
  });
}

/** Place the clock in elapsed real time, including plans spanning a DST change. */
export function currentTimePosition(slots, now = Date.now()) {
  if (!Array.isArray(slots) || !slots.length || !finite(now)) return null;
  const start = timestamp(slots[0]?.start), end = timestamp(slots.at(-1)?.end);
  if (!finite(start) || !finite(end) || end <= start || now < start || now >= end) return null;
  return (now - start) / (end - start) * 100;
}

/** Generate source transitions from the same contiguous slots shown by the bar. */
export function buildSwitches(slots, supplied = []) {
  const events = [];
  for (let index = 1; index < slots.length; index += 1) {
    const prior = slots[index - 1], current = slots[index];
    if (prior.strategy === current.strategy) continue;
    const enriched = Array.isArray(supplied) ? supplied.find((event) => timestamp(event?.at) === timestamp(current.start)) : undefined;
    const trend = finite(prior.electricity_price) && finite(current.electricity_price)
      ? current.electricity_price > prior.electricity_price ? "rising" : current.electricity_price < prior.electricity_price ? "falling" : "unchanged"
      : "unknown";
    let reason = current.strategy === "hybrid" ? "capacity_support" : current.strategy === "gas" ? "gas_cheaper" : "hp_cheaper";
    if (current.strategy === "gas" && finite(current.hp_hourly_cost) && finite(current.gas_hourly_cost) && Math.abs(current.hp_hourly_cost - current.gas_hourly_cost) < 1e-9) reason = "cost_tie";
    events.push({ ...enriched, ...current, at: current.start, from: prior.strategy, to: current.strategy, reason_key: enriched?.reason_key || reason, electricity_trend: trend });
  }
  return events;
}

/** Explain economics without pretending every switch is caused by rising prices. */
export function switchReason(event, names = {}, language = "en", capacity = null) {
  const text = dictionary(language), kind = event.to || event.strategy;
  const values = { name: sourceName(kind, names, language), price: money(event.electricity_price, language), temperature: `${number(event.outside_temperature, language)} °C`, demand: number(event.heat_demand_kw, language), capacity: number(capacity, language) };
  if (event.reason_key === "cost_tie") return text.tieReason;
  if (kind === "hybrid") return finite(event.heat_demand_kw) && finite(capacity) ? fill(text.hybridReason, values) : text.hybridUnknown;
  if (kind === "gas") return fill(event.electricity_trend === "rising" ? text.risingReason : text.gasReason, values);
  return fill(text.hpReason, values);
}

export function validateCardConfig(config) {
  if (!config || typeof config !== "object" || typeof config.entity !== "string" || !/^sensor\.[a-z0-9_]+$/.test(config.entity)) throw new Error("Select a Smart house heating Forward plan sensor.");
  if (config.control_entity && (typeof config.control_entity !== "string" || !/^switch\.[a-z0-9_]+$/.test(config.control_entity))) throw new Error("The automatic-control entity must be a switch.");
  if (config.show_control !== undefined && typeof config.show_control !== "boolean") throw new Error("show_control must be a boolean.");
  if (config.title !== undefined && typeof config.title !== "string") throw new Error("The card title must be text.");
  return Object.fromEntries(Object.entries({ show_control: false, ...config }).filter(([key]) => CONFIG_KEYS.has(key)));
}

const STYLES = `
  :host{display:block;--shh-hp:#59b5ff;--shh-gas:#ff9a4f;--shh-hybrid:#c7ff51;--shh-ink:#14200d;--shh-text:var(--primary-text-color,#202a23);--shh-muted:var(--secondary-text-color,#697267);--shh-line:var(--divider-color,rgba(127,140,130,.26));--shh-surface:var(--ha-card-background,var(--card-background-color,#fff));font-family:var(--paper-font-body1_-_font-family,system-ui,sans-serif);color:var(--shh-text)}
  *{box-sizing:border-box}[hidden]{display:none!important}ha-card{display:block;overflow:hidden;background:var(--shh-surface);border:var(--ha-card-border-width,1px) solid var(--shh-line);border-radius:var(--ha-card-border-radius,24px);color:var(--shh-text)}button{font:inherit;cursor:pointer}button:focus-visible,select:focus-visible,input:focus-visible{outline:2px solid var(--primary-color,#03a9f4);outline-offset:3px}button:disabled{opacity:.55;cursor:default}h1,h2,h3,p{margin:0}.wrap{padding:24px}.header,.heading,.status-row,.legend,.legend-item{display:flex;align-items:center;gap:12px}.header{justify-content:space-between;align-items:flex-start}.title{font-size:20px;font-weight:650;line-height:1.3}.zone,.muted,.note{color:var(--shh-muted)}.zone{font-size:13px;margin-top:3px}.status-row{flex-wrap:wrap;font-size:12px;margin-top:14px}.status{border:1px solid var(--shh-line);border-radius:20px;padding:6px 10px}.status.armed{background:color-mix(in srgb,var(--shh-hybrid) 10%,transparent)}.control-button{border:0;border-radius:20px;padding:9px 14px;background:var(--shh-hybrid);color:var(--shh-ink);font-weight:550}.control-button.pause{background:var(--secondary-background-color,rgba(127,140,130,.12));color:var(--shh-text)}.tabs{display:flex;gap:18px;border-bottom:1px solid var(--shh-line);margin:18px 0 24px}.tab{border:0;border-bottom:2px solid transparent;padding:10px 0;background:none;color:var(--shh-muted)}.tab[aria-selected=true]{border-bottom-color:var(--primary-color,#03a9f4);color:var(--shh-text)}.heading{justify-content:space-between;align-items:flex-start}.eyebrow{text-transform:uppercase;letter-spacing:.1em;color:var(--shh-muted);font-size:11px;font-weight:700;margin-bottom:8px}.heading h2{font-size:clamp(20px,3vw,27px);line-height:1.25;font-weight:700;letter-spacing:-.025em}.range{border:1px solid var(--shh-line);border-radius:99px;color:var(--shh-muted);padding:6px 11px;font-size:12px;white-space:nowrap}.next-switch{display:flex;gap:16px;align-items:center;margin-top:24px;padding:19px;border:1px solid color-mix(in srgb,var(--shh-hybrid) 30%,var(--shh-line));border-radius:18px;background:linear-gradient(100deg,color-mix(in srgb,var(--shh-hybrid) 11%,var(--shh-surface)),var(--shh-surface))}.switch-icon{display:grid;place-items:center;flex:0 0 44px;height:44px;background:var(--shh-hybrid);border-radius:14px;color:var(--shh-ink);font-size:28px;font-weight:700}.next-label{font-size:12px;color:var(--shh-muted);margin-bottom:4px}.next-title{font-size:18px;font-weight:700;line-height:1.35}.next-reason{font-size:13px;color:var(--shh-muted);line-height:1.5;margin-top:5px}.timeline-scroll{overflow-x:auto;margin-top:28px;padding:12px 2px 6px;scrollbar-width:thin;scrollbar-color:var(--shh-line) transparent}.timeline-inner{min-width:calc(var(--hours) * 22px)}.axis,.bar,.temperatures{display:grid;grid-template-columns:repeat(var(--hours),minmax(0,1fr))}.axis{font-size:11px;color:var(--shh-muted);margin-bottom:8px;height:26px}.axis span{position:relative;white-space:nowrap}.axis span:after{content:'';position:absolute;bottom:0;left:0;height:7px;width:1px;background:var(--shh-line)}.timeline-track{position:relative;margin-top:28px}.now-marker{position:absolute;top:-5px;bottom:-4px;left:var(--now-position);width:2px;z-index:2;background:var(--shh-text);box-shadow:0 0 0 1px var(--shh-surface);pointer-events:none}.now-label{position:absolute;top:-24px;left:0;display:block;padding:3px 7px;border-radius:6px;background:var(--shh-text);color:var(--shh-surface);font-size:11px;font-weight:700;line-height:16px;white-space:nowrap;box-shadow:0 0 0 1px var(--shh-surface)}.now-marker.at-end .now-label{left:auto;right:0}.bar{border-radius:18px;overflow:hidden}.hour{--source:var(--shh-hp);position:relative;min-height:130px;border:0;border-radius:0;padding:0;background:linear-gradient(to bottom,color-mix(in srgb,var(--source) 58%,var(--shh-surface)),var(--source));color:#13202a;box-shadow:inset -1px 0 0 rgba(30,40,40,.18)}.hour.gas{--source:var(--shh-gas)}.hour.hybrid{--source:var(--shh-hybrid)}.hour.changed:before{content:'';position:absolute;inset:0 auto 0 0;width:3px;background:var(--shh-text)}.hour.changed:after{content:'';position:absolute;top:0;left:-4px;border-left:6px solid transparent;border-right:6px solid transparent;border-top:8px solid var(--shh-text)}.hour[aria-pressed=true]{box-shadow:inset 0 0 0 2px var(--shh-text)}.hour-label{position:absolute;bottom:10px;left:50%;writing-mode:vertical-rl;transform:translateX(-50%) rotate(180deg);white-space:nowrap;max-height:108px;text-overflow:ellipsis;overflow:hidden;font-size:11px;font-weight:650}.temperatures{font-size:11px;font-weight:600;color:var(--shh-muted);margin-top:7px}.temperatures span{text-align:center}.selected-detail{font-size:12px;color:var(--shh-muted);line-height:1.6;margin-top:12px;min-height:20px}.legend{flex-wrap:wrap;font-size:12px;margin-top:20px;gap:8px 18px}.legend-item{gap:7px}.dot{display:inline-block;width:10px;height:10px;border-radius:50%;background:var(--shh-hp);flex:none}.dot.gas{background:var(--shh-gas)}.dot.hybrid{background:var(--shh-hybrid)}.note{font-size:12px;line-height:1.55;margin-top:14px}.switch-list{display:grid;grid-template-columns:repeat(auto-fit,minmax(210px,1fr));gap:10px;margin-top:22px}.switch-event{display:flex;align-items:flex-start;gap:12px;text-align:left;background:var(--secondary-background-color,color-mix(in srgb,var(--shh-text) 3%,var(--shh-surface)));border:1px solid var(--shh-line);border-radius:15px;padding:15px;color:var(--shh-text)}.switch-event time{font-weight:700;white-space:nowrap;font-size:13px}.switch-name{display:flex;align-items:center;gap:6px;font-weight:650;font-size:13px}.switch-meta{font-size:12px;color:var(--shh-muted);margin-top:4px}.switch-explanation{font-size:12px;color:var(--shh-muted);line-height:1.5;margin-top:7px}.empty{padding:25px 0;line-height:1.5}.empty strong{display:block;margin-bottom:8px}.advanced-heading h2{font-size:23px;margin-bottom:8px}.advanced-heading p{font-size:13px;line-height:1.5;color:var(--shh-muted)}.table{width:100%;border-collapse:collapse;font-size:13px;margin-top:22px}.table th,.table td{padding:12px 10px;border-bottom:1px solid var(--shh-line);text-align:left;overflow-wrap:anywhere;vertical-align:top}.table thead th{color:var(--shh-muted);font-size:11px;text-transform:uppercase;letter-spacing:.08em}.table tbody th{width:40%;font-weight:600}.table tbody td:nth-child(2){font-weight:650;font-variant-numeric:tabular-nums;width:34%}.table .group th{font-size:11px;letter-spacing:.07em;color:var(--shh-muted);text-transform:uppercase;background:var(--secondary-background-color,color-mix(in srgb,var(--shh-text) 3%,var(--shh-surface)));padding-top:17px}.origin{font-size:11px;display:inline-flex;max-width:100%;align-items:center;padding:4px 8px;border:1px solid var(--shh-line);border-radius:30px;font-weight:600;white-space:normal}.origin.live{background:color-mix(in srgb,var(--shh-hybrid) 12%,transparent)}.origin.input,.origin.profile{background:color-mix(in srgb,var(--shh-hp) 12%,transparent)}.origin.calculated,.origin.estimated{background:color-mix(in srgb,var(--shh-gas) 12%,transparent)}.metric-detail{display:block;font-size:11px;font-weight:400;color:var(--shh-muted);margin-top:4px}.error{font-size:12px;color:var(--error-color,#b00020);line-height:1.5;margin-top:12px}.plan-caveat{font-size:11px;color:var(--shh-muted);line-height:1.5;margin-top:10px}
  @media(max-width:600px){.wrap{padding:18px}.heading{flex-wrap:wrap;gap:10px}.heading h2{font-size:22px}.next-switch{padding:15px;gap:12px}.next-title{font-size:16px}.next-reason{font-size:12px}.range{font-size:11px}.table th,.table td{padding:10px 6px}.table{font-size:13px}.origin{font-size:11px;padding:4px 5px}.switch-list{grid-template-columns:1fr}.status-row{align-items:flex-start}.switch-icon{flex-basis:38px;height:38px;font-size:24px}.tabs{gap:16px}}
  .hour.historical{opacity:.55}.hour.unknown{background:repeating-linear-gradient(45deg,var(--shh-line),var(--shh-line) 4px,var(--shh-surface) 4px,var(--shh-surface) 10px)}.cached-advice{padding:14px;border:1px solid var(--shh-gas);border-radius:12px;color:var(--shh-text);font-size:13px;line-height:1.6;margin-bottom:18px}
  .readiness,.input-checks{margin-top:16px;border:1px solid var(--shh-line);border-radius:12px;padding:12px;font-size:12px;line-height:1.55}.readiness ul{padding-left:20px}.readiness details,.input-checks dl{margin-top:8px}.readiness summary,.input-checks summary{cursor:pointer}.weekly{white-space:pre-line}.input-checks dl{display:grid;grid-template-columns:1fr 2fr;gap:4px 12px}.input-checks dd{margin:0;overflow-wrap:anywhere}
  @media(pointer:coarse){.timeline-inner{min-width:calc(var(--hours) * 44px)}.tab,.control-button{min-height:44px}.switch-event{min-height:44px}}
  @media(prefers-reduced-motion:no-preference){.control-button{transition:opacity .15s}.hour{transition:filter .15s}.hour:hover{filter:brightness(1.08)}}
`;

export class SmartHouseHeatingCard extends HTMLElement {
  constructor() {
    super(); this.attachShadow({ mode: "open" }); this._tab = "planning"; this._selected = 0; this._busy = false; this._error = "";
    this.shadowRoot.addEventListener("click", (event) => this._click(event));
    this.shadowRoot.addEventListener("keydown", (event) => this._key(event));
  }
  static getConfigElement() { return document.createElement("smart-house-heating-card-editor"); }
  static getStubConfig(hass) {
    const entity = Object.values(hass?.states || {}).find((state) => state.entity_id?.startsWith("sensor.") && Array.isArray(state.attributes?.slots) && state.attributes?.source_names)?.entity_id;
    return { entity: entity || "", show_control: false };
  }
  setConfig(config) { this._config = validateCardConfig(config); this._selected = 0; this._render(); }
  set hass(hass) {
    const before = this._hass?.states?.[this._config?.entity], beforeControl = this._hass?.states?.[this._controlId()];
    const language = langOf(this._hass); this._hass = hass;
    if (before !== hass?.states?.[this._config?.entity] || beforeControl !== hass?.states?.[this._controlId()] || language !== langOf(hass) || !this.shadowRoot.firstChild) this._render();
  }
  get hass() { return this._hass; }
  connectedCallback() { this._render(); this._timer = setInterval(() => this._render(), 30000); }
  disconnectedCallback() { clearInterval(this._timer); }
  getCardSize() { return this._tab === "advanced" ? 9 : 7; }
  getGridOptions() { return { columns: 12, min_columns: 6, rows: "auto" }; }
  _controlId() {
    const linked = this._hass?.states?.[this._config?.entity]?.attributes?.control?.entity_id;
    if (typeof linked !== "string" || !/^switch\.[a-z0-9_]+$/.test(linked)) return null;
    return this._config?.control_entity && this._config.control_entity !== linked ? null : linked;
  }
  _controlStatus(text, attributes) {
    const state = this._hass?.states?.[this._controlId()];
    const armed = state ? state.state === "on" : attributes.control?.armed === true;
    if (attributes.control?.recovery_pending) return { label: text.recovery, armed };
    if (attributes.control?.status === "temperature_fallback") return { label: text.fallback, armed };
    if (attributes.control?.status === "minimum_dwell") return { label: text.dwell, armed };
    if (armed) return { label: text.controlled, armed };
    return { label: !attributes.control?.status || ["advisory", "manual_pause", "unloaded"].includes(attributes.control.status) ? text.advice : text.paused, armed };
  }
  _render() {
    if (!this._config) return;
    const language = langOf(this._hass), text = dictionary(language);
    const now = Date.now();
    const model = normalizePlan(this._hass?.states?.[this._config.entity], now);
    const display = advisoryDisplay(model, now);
    const attributes = model.attributes, control = this._controlStatus(text, attributes);
    const timezone = attributes.timezone || this._hass?.config?.time_zone || "UTC";
    const scroll = this.shadowRoot.querySelector(".timeline-scroll")?.scrollLeft || 0;
    const focus = this.shadowRoot.activeElement?.dataset?.focus;
    const title = this._config.title || "Smart house heating", zone = attributes.zone_name || "";
    let controls = "";
    if (this._config.show_control) {
      const state = this._hass?.states?.[this._controlId()];
      const available = !!state && ["on", "off"].includes(state.state);
      controls = `<button class="control-button ${control.armed ? "pause" : ""}" data-action="control" data-focus="control" ${this._busy || (this._needsSetup(attributes) ? !this._canConfigure(attributes) : !available || (!control.armed && (!model.valid || !controlReady(attributes)))) ? "disabled" : ""}>${escapeHTML(control.armed ? text.controlOff : text.controlOn)}</button>`;
    }
    this.shadowRoot.innerHTML = `<style>${STYLES}</style><ha-card><div class="wrap"><header class="header"><div><h1 class="title">${escapeHTML(title)}</h1>${zone ? `<p class="zone">${escapeHTML(zone)}</p>` : ""}</div></header><div class="status-row"><span class="status ${control.armed ? "armed" : ""}">${escapeHTML(control.label)}</span>${controls}</div>${this._readiness(attributes, text)}<nav class="tabs" role="tablist" aria-label="${escapeHTML(title)}"><button class="tab" id="planning-tab" role="tab" aria-selected="${this._tab === "planning"}" aria-controls="content" data-tab="planning" data-focus="planning-tab">${text.planning}</button><button class="tab" id="advanced-tab" role="tab" aria-selected="${this._tab === "advanced"}" aria-controls="content" data-tab="advanced" data-focus="advanced-tab">${text.advanced}</button></nav><section id="content" role="tabpanel" aria-labelledby="${this._tab}-tab">${this._tab === "advanced" ? this._advanced(display, text, language, timezone) : this._planning(display, text, language, timezone, now)}</section>${this._error ? `<p class="error" role="alert">${escapeHTML(this._error)}</p>` : ""}${this._config.show_control && this._config.control_entity && !this._controlId() ? `<p class="error">${text.controlMismatch}</p>` : ""}</div></ha-card>`;
    const viewport = this.shadowRoot.querySelector(".timeline-scroll"); if (viewport) viewport.scrollLeft = scroll;
    if (focus) this.shadowRoot.querySelector(`[data-focus="${focus}"]`)?.focus({ preventScroll: true });
  }
  _readiness(attributes, text) {
    if (attributes.control?.mode === "advice") return `<section class="readiness"><p>${text.adviceSetup}</p></section>`;
    const report = attributes.control?.readiness, fresh = controlReady(attributes);
    const issues = Array.isArray(report?.issues) ? report.issues.slice(0, 100) : [];
    const warnings = Array.isArray(report?.warnings) ? report.warnings.slice(0, 40) : [];
    const list = issues.map((item) => `<li>${escapeHTML(item?.message || "")}</li>`).join("");
    return `<section class="readiness" aria-label="${text.readiness}"><strong>${text.readiness}: ${fresh ? text.ready : text.blocked}</strong>${attributes.control?.mode === "autonomous" ? `<p class="note">${text.autonomousNotice}</p>` : ""}${list ? `<ul>${list}</ul>` : !fresh ? `<p>${text.readinessExpired}</p>` : ""}<details><summary>${text.warnings}</summary>${warnings.map((item) => `<p>${escapeHTML(item)}</p>`).join("")}${report?.schedule_summary ? `<p class="weekly">${escapeHTML(report.schedule_summary)}</p>` : ""}</details></section>`;
  }
  _inputChecks(attrs, text) {
    const report = attrs.input_validation;
    if (!report || typeof report !== "object") return "";
    const rows = [[text.electricity, report.value], [text.value, report.unit], [text.fetched, report.fetched_at], [text.reported, report.last_reported], [text.age, report.age_seconds], [text.basis, report.freshness_basis], [text.fields, Array.isArray(report.fields) ? report.fields.join(", ") : ""], [text.usable, report.coverage?.hours]];
    if (report.gas) rows.push([text.gas, `${report.gas.value ?? "—"} ${report.gas.unit ?? ""}`], [`${text.gas} · ${text.fetched}`, report.gas.fetched_at], [`${text.gas} · ${text.reported}`, report.gas.last_reported]);
    return `<details class="input-checks" open><summary>${text.mapping}</summary><dl>${rows.map(([key, value]) => `<dt>${escapeHTML(key)}</dt><dd>${escapeHTML(value ?? "—")}</dd>`).join("")}</dl>${[...(Array.isArray(report.issues) ? report.issues : []), ...(Array.isArray(report.warnings) ? report.warnings : [])].slice(0, 50).map((value) => `<p>${escapeHTML(value)}</p>`).join("")}</details>`;
  }
  _planning(model, text, language, timezone, now = Date.now()) {
    if (!model.valid) return `<div class="empty" role="status"><strong>${text.invalid}</strong><p class="muted">${model.reason === "missing_entity" ? text.missingEntity : model.reason.startsWith("stale") ? text.stale : text.missing}</p>${["gap_today", "forecast_gap", "tomorrow_not_published"].includes(model.attributes.input_validation?.coverage?.status) ? `<p>${text[model.attributes.input_validation.coverage.status]}</p>` : ""}${(Array.isArray(model.attributes.input_validation?.issues) ? model.attributes.input_validation.issues : []).slice(0, 10).map((value) => `<p>${escapeHTML(value)}</p>`).join("")}</div>`;
    const { slots, attributes } = model, names = attributes.source_names;
    const history = planningHistory(attributes, slots), timeline = [...history, ...slots];
    this._selected = Math.max(-history.length, Math.min(this._selected, slots.length - 1));
    const events = buildSwitches(slots, attributes.switches), next = events[0], selected = timeline[this._selected + history.length];
    const nextTitle = next ? `${formatTime(next.at, language, timezone, true)} ${text.switchTo} ${sourceName(next.to, names, language)}` : `${text.noSwitch} — ${text.continue.toLowerCase()} ${sourceName(slots[0].strategy, names, language)}`;
    const reason = next ? switchReason(next, names, language, attributes.source_profiles?.hp?.capacity_kw) : text.noSwitchReason;
    const range = slots.length === 24 ? `24 ${text.ahead}` : `${slots.length} ${text.limited}`;
    const priceCoverage = attributes.input_validation?.coverage?.status;
    const limitNote = attributes.status === "limited_missing_gas" ? text.gasLimited : attributes.status === "limited_missing_weather" ? text.weatherLimited : ["gap_today", "forecast_gap", "tomorrow_not_published"].includes(priceCoverage) ? text[priceCoverage] : text.awaiting;
    const position = currentTimePosition(timeline, now);
    const marker = position === null ? "" : `<div class="now-marker${position > 50 ? " at-end" : ""}" style="--now-position:${position.toFixed(6)}%"><time class="now-label" datetime="${new Date(now).toISOString()}">${text.now} ${escapeHTML(formatTime(now, language, timezone))}</time></div>`;
    const axis = timeline.map((slot, index) => `<span>${index % 6 === 0 ? escapeHTML(formatTime(slot.start, language, timezone, index > 0)) : ""}</span>`).join("");
    const bar = timeline.map((slot, index) => {
      const label = `${slot.historical ? text.history + " · " : ""}${formatTime(slot.start, language, timezone, true)} · ${slot.strategy === "unknown" ? text.noHistory : sourceName(slot.strategy, names, language)} · ${text.electricity} ${money(slot.electricity_price, language)}/kWh · ${number(slot.outside_temperature, language)} °C`;
      return `<button type="button" class="hour ${slot.strategy}${slot.historical ? " historical" : ""}${index && slot.strategy !== timeline[index - 1].strategy ? " changed" : ""}" data-hour="${index-history.length}" data-focus="hour-${index-history.length}" aria-pressed="${this._selected === index-history.length}" aria-label="${escapeHTML(label)}" title="${escapeHTML(label)}"><span class="hour-label">${index % 3 === 0 || (index && slot.strategy !== timeline[index - 1].strategy) ? escapeHTML(slot.strategy === "unknown" ? "—" : shortSourceName(slot.strategy, names, language)) : ""}</span></button>`;
    }).join("");
    const temperatures = timeline.map((slot, index) => `<span>${index % 3 === 0 ? `${number(slot.outside_temperature, language, 0)}°` : ""}</span>`).join("");
    const legend = ["hp", "gas", "hybrid"].filter((kind) => kind === "hybrid" ? slots.some((slot) => slot.strategy === kind) || (names?.hp && names?.gas) : names?.[kind] || slots.some((slot) => slot.strategy === kind)).map((kind) => `<span class="legend-item"><span class="dot ${kind}"></span>${escapeHTML(sourceName(kind, names, language))}</span>`).join("");
    const list = events.slice(0, 6).map((event) => `<button type="button" class="switch-event" data-hour="${slots.findIndex((slot) => slot.start === event.at)}"><time datetime="${escapeHTML(event.at)}">${escapeHTML(formatTime(event.at, language, timezone, true))}</time><div><div class="switch-name"><span class="dot ${event.to}"></span>${text.to} ${escapeHTML(sourceName(event.to, names, language))}</div><p class="switch-meta">${escapeHTML(money(event.electricity_price, language))}/kWh · ${number(event.outside_temperature, language)} °C</p><p class="switch-explanation">${escapeHTML(switchReason(event, names, language, attributes.source_profiles?.hp?.capacity_kw))}</p></div></button>`).join("");
    return `${model.cached ? `<p class="cached-advice" role="status">${text.cached}${(attributes.input_validation?.issues || []).map(issue=>`<br>${escapeHTML(issue)}`).join("")}</p>` : ""}<div class="heading"><div><div class="eyebrow">${text.eyebrow}</div><h2>${text.heading}</h2></div><span class="range">${range} · ${text.history}</span></div><div class="next-switch" role="status"><span class="switch-icon" aria-hidden="true">${next ? "↻" : "✓"}</span><div><div class="next-label">${text.next}</div><div class="next-title">${escapeHTML(nextTitle)}</div><p class="next-reason">${escapeHTML(reason)}</p></div></div><div class="timeline-scroll"><div class="timeline-inner" style="--hours:${timeline.length}"><div class="axis" aria-hidden="true">${axis}</div><div class="timeline-track"><div class="bar" aria-label="${text.eyebrow}">${bar}</div>${marker}</div><div class="temperatures" aria-hidden="true">${temperatures}</div></div></div><p class="selected-detail" aria-live="polite">${text.selected}: <b>${escapeHTML(formatTime(selected.start, language, timezone, true))} · ${escapeHTML(selected.strategy === "unknown" ? text.noHistory : sourceName(selected.strategy, names, language))}</b> · ${text.electricity} ${escapeHTML(money(selected.electricity_price, language))}/kWh · ${text.gas} ${escapeHTML(money(selected.gas_price, language))}/m³ · ${text.outdoor} ${number(selected.outside_temperature, language)} °C · ${text.target} ${number(selected.target_temperature, language)} °C${selected.gas_estimated ? ` · ${text.estimatedGas}` : ""}</p><div class="legend">${legend}</div><p class="note">${slots.length < 24 ? `${limitNote} ` : ""}${text.published}</p><div class="switch-list">${list}</div><p class="plan-caveat">${text.planned}</p>`;
  }
  _advanced(model, text, language, timezone) {
    const attrs = model.attributes;
    const sourceMetrics = model.cached ? attrs.advisory_metrics : attrs.advanced_metrics;
    const metrics = Array.isArray(sourceMetrics) ? sourceMetrics.slice(0, 80) : [];
    const sections = ["current_inputs", "source_profiles", "assumptions"];
    let rows = "";
    for (const section of sections) {
      const selected = metrics.filter((metric) => metric?.section === section);
      if (!selected.length) continue;
      rows += `<tr class="group"><th colspan="3">${text[section]}</th></tr>`;
      rows += selected.map((metric) => {
        const label = METRICS[metric.key]?.[language === "nl" ? 1 : 0] || String(metric.key || "");
        const origin = !model.valid && section === "current_inputs" ? "unavailable" : ["live", "input", "calculated", "estimated", "profile", "unavailable"].includes(metric.origin) ? metric.origin : "unavailable";
        const value = !model.valid && section === "current_inputs" ? null : metric.value;
        const formatted = this._formatMetric(metric.key, value, metric.unit, language, timezone, text);
        const help = ["heat_pump_model", "boiler_model"].includes(metric.key) ? text.modelHelp : metric.key === "heat_loss_w_m2" ? language === "nl" ? "W/m² bij 20 °C temperatuurverschil; geen W/m²K." : "W/m² at a 20 °C temperature difference; not W/m²K." : "";
        return `<tr><th scope="row">${escapeHTML(label)}${help ? `<small class="metric-detail">${escapeHTML(help)}</small>` : ""}</th><td>${escapeHTML(formatted)}</td><td><span class="origin ${origin}">${text[origin]}</span></td></tr>`;
      }).join("");
    }
    return `${model.cached ? `<p class="cached-advice" role="status">${text.cached}</p>` : ""}<header class="advanced-heading"><div class="eyebrow">${text.advanced}</div><h2>${text.advancedHeading}</h2><p>${text.advancedIntro}</p></header>${!model.valid ? `<p class="note">${model.reason.startsWith("stale") ? text.stale : model.reason === "missing_entity" ? text.missingEntity : text.missing}</p>` : ""}${this._inputChecks(attrs, text)}${rows ? `<table class="table"><thead><tr><th scope="col">${text.variable}</th><th scope="col">${text.value}</th><th scope="col">${text.origin}</th></tr></thead><tbody>${rows}</tbody></table>` : `<p class="empty muted">${text.noMetrics}</p>`}<p class="note">${text.metricHelp}</p>`;
  }
  _formatMetric(key, value, unit, language, timezone, text) {
    if (value === null || value === undefined) return "—";
    if (typeof value === "boolean") return value ? text.enabled : text.disabled;
    if (["prices_updated_at", "weather_updated_at"].includes(key)) return Number.isFinite(timestamp(value)) ? formatTime(value, language, timezone, true) : "—";
    if (key === "weather_location" && typeof value === "object" && !Array.isArray(value)) return `${String(value.provider || "Open-Meteo")} · ${number(value.latitude, language, 4)}, ${number(value.longitude, language, 4)}`;
    if (key === "boiler_efficiency" && finite(value)) return `${number(value, language)}%`;
    if (String(unit).startsWith("EUR/") && finite(value)) return `${money(value, language)}/${String(unit).slice(4)}`;
    return `${typeof value === "number" ? number(value, language, key === "cop" ? 3 : 2) : String(value)}${unit ? ` ${unit}` : ""}`;
  }
  _click(event) {
    const button = event.target.closest?.("button"); if (!button) return;
    if (button.dataset.tab) { this._tab = button.dataset.tab; this._error = ""; this._render(); }
    if (button.dataset.hour !== undefined) { this._selected = Number(button.dataset.hour); this._render(); }
    if (button.dataset.action === "control") void this._toggleControl();
  }
  _key(event) {
    if (event.target.dataset.tab && ["ArrowLeft", "ArrowRight"].includes(event.key)) {
      event.preventDefault(); this._tab = this._tab === "planning" ? "advanced" : "planning"; this._render(); this.shadowRoot.querySelector(`[data-tab="${this._tab}"]`)?.focus();
    }
    if (event.target.dataset.hour !== undefined && ["ArrowLeft", "ArrowRight", "Home", "End"].includes(event.key)) {
      const model = advisoryDisplay(normalizePlan(this._hass?.states?.[this._config.entity])); if (!model.valid) return;
      event.preventDefault(); const direction = event.key === "ArrowLeft" ? -1 : 1;
      this._selected = event.key === "Home" ? -2 : event.key === "End" ? model.slots.length - 1 : Math.max(-2, Math.min(model.slots.length - 1, this._selected + direction));
      this._render(); this.shadowRoot.querySelector(`[data-hour="${this._selected}"]`)?.focus();
    }
  }
  _needsSetup(attrs) { return !["autonomous"].includes(attrs.control?.mode) || attrs.control?.autonomous_confirmed !== true; }
  _canConfigure(attrs) { return typeof attrs.control?.config_entry_id === "string" && /^[A-Z0-9]{26}$/i.test(attrs.control.config_entry_id); }
  _openConfiguration(attrs, text) {
    if (!this._canConfigure(attrs)) return;
    if (window.history?.pushState && window.dispatchEvent) {
      window.history.pushState(null, "", "/config/integrations/integration/smart_house_heating");
      window.dispatchEvent(new CustomEvent("location-changed", {detail:{replace:false}}));
      this.dispatchEvent(new CustomEvent("hass-notification", {detail:{message:text.configureFirst},bubbles:true,composed:true}));
    } else { this._error = text.configureFirst; this._render(); }
  }
  async _toggleControl() {
    const text = dictionary(langOf(this._hass)), id = this._controlId(), state = this._hass?.states?.[id];
    if (this._config.show_control && !this._busy && this._needsSetup(this._hass?.states?.[this._config.entity]?.attributes || {}) && state?.state !== "on") {
      this._openConfiguration(this._hass.states[this._config.entity].attributes, text); return;
    }
    if (!this._config.show_control || !id || !state || !["on", "off"].includes(state.state) || this._busy) return;
    const turnOn = state.state !== "on";
    if (turnOn && (!normalizePlan(this._hass.states[this._config.entity]).valid || !controlReady(this._hass.states[this._config.entity]?.attributes))) return;
    this._busy = true; this._error = ""; this._render();
    try { await this._hass.callService("switch", turnOn ? "turn_on" : "turn_off", { entity_id: id }); }
    catch { this._error = text.controlError; }
    finally { this._busy = false; this._render(); }
  }
}

const EDITOR_STYLES = `:host{display:block;color:var(--primary-text-color);font:14px/1.5 system-ui,sans-serif}.fields{display:grid;gap:18px}label{display:grid;gap:7px}label span{font-size:12px;color:var(--secondary-text-color)}input,select{width:100%;box-sizing:border-box;min-height:44px;border:1px solid var(--divider-color);border-radius:6px;padding:10px;background:var(--card-background-color);color:var(--primary-text-color);font:inherit}input:focus-visible,select:focus-visible{outline:2px solid var(--primary-color);outline-offset:2px}.check{display:flex;align-items:center;gap:10px}.check input{width:20px;min-height:20px;accent-color:var(--primary-color)}.note{font-size:12px;color:var(--secondary-text-color);line-height:1.6;margin:0}`;

export class SmartHouseHeatingCardEditor extends HTMLElement {
  constructor() { super(); this.attachShadow({ mode: "open" }); this.shadowRoot.addEventListener("change", (event) => this._change(event)); }
  setConfig(config) { this._config = { show_control: false, ...config }; this._render(); }
  set hass(hass) {
    this._hass = hass;
    const signature = this._signature();
    if (signature !== this._viewSignature) this._render();
  }
  _signature() {
    const sensors = Object.values(this._hass?.states || {}).filter((state) => state.entity_id?.startsWith("sensor.") && Array.isArray(state.attributes?.slots) && state.attributes?.source_names).map((state) => [state.entity_id, state.attributes.friendly_name || "", state.attributes.control?.entity_id || ""]);
    return JSON.stringify([langOf(this._hass), this._config?.entity || "", sensors]);
  }
  _render() {
    if (!this._config) return;
    this._viewSignature = this._signature();
    const text = dictionary(langOf(this._hass));
    const candidates = Object.values(this._hass?.states || {}).filter((state) => state.entity_id?.startsWith("sensor.") && Array.isArray(state.attributes?.slots) && state.attributes?.source_names);
    const known = candidates.some((state) => state.entity_id === this._config.entity);
    const linked = this._hass?.states?.[this._config.entity]?.attributes?.control?.entity_id;
    const options = `<option value="">${text.selectSensor}</option>${!known && this._config.entity ? `<option value="${escapeHTML(this._config.entity)}">${escapeHTML(this._config.entity)}</option>` : ""}${candidates.map((state) => `<option value="${escapeHTML(state.entity_id)}">${escapeHTML(state.attributes.friendly_name || state.entity_id)} · ${escapeHTML(state.entity_id)}</option>`).join("")}`;
    this.shadowRoot.innerHTML = `<style>${EDITOR_STYLES}</style><div class="fields"><label><span>${text.planSensor}</span><select data-key="entity">${options}</select></label>${!candidates.length ? `<p class="note">${text.editorMissing}</p>` : ""}<label><span>${text.title}</span><input data-key="title" value="${escapeHTML(this._config.title || "")}"></label><label class="check"><input type="checkbox" data-key="show_control" ${this._config.show_control ? "checked" : ""}>${text.showControl}</label>${this._config.show_control ? `<label><span>${text.controlEntity}</span><select data-key="control_entity"><option value="">${text.selectControl}</option>${typeof linked === "string" && /^switch\.[a-z0-9_]+$/.test(linked) ? `<option value="${escapeHTML(linked)}">${escapeHTML(linked)}</option>` : ""}</select></label>` : ""}<p class="note">${text.editorHelp}</p></div>`;
    const select = this.shadowRoot.querySelector('[data-key="entity"]'); select.value = this._config.entity || "";
    const control = this.shadowRoot.querySelector('[data-key="control_entity"]'); if (control) control.value = this._config.control_entity || "";
  }
  _change(event) {
    const key = event.target.dataset.key; if (!key) return;
    const config = { ...this._config, [key]: key === "show_control" ? event.target.checked : event.target.value };
    if (key === "entity") delete config.control_entity;
    if (key === "title" && !config.title) delete config.title;
    if (key === "control_entity" && !config.control_entity) delete config.control_entity;
    this._config = config;
    this.dispatchEvent(new CustomEvent("config-changed", { detail: { config: { ...config } }, bubbles: true, composed: true }));
    this._render();
  }
}

if (!customElements.get("smart-house-heating-card")) customElements.define("smart-house-heating-card", SmartHouseHeatingCard);
if (!customElements.get("smart-house-heating-card-editor")) customElements.define("smart-house-heating-card-editor", SmartHouseHeatingCardEditor);
window.customCards = window.customCards || [];
if (!window.customCards.some((card) => card.type === "smart-house-heating-card")) window.customCards.push({ type: "smart-house-heating-card", name: "Smart house heating", description: "Heating plan, source changes and advanced metrics", preview: true });
