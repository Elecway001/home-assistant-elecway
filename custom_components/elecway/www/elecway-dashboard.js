/** Elecway Core dashboard strategy. No build step or external cards required. */
const POWER_METRICS = [
  ["output_power", "输出功率", "Output power", "mdi:home-lightning-bolt-outline", "output"],
  ["pv_power", "光伏功率", "PV power", "mdi:solar-power-variant-outline", "solar"],
  ["battery_power", "电池功率", "Battery power", "mdi:battery-outline", "battery"],
];
const ENERGY_METRICS = [
  ["pv_daily_generation", "pv_total_generation", "光伏发电", "PV generation", "mdi:solar-power-variant-outline", "solar"],
  ["battery_daily_charge", "battery_total_charge", "充电", "Charge", "mdi:battery-arrow-up-outline", "battery"],
  ["battery_daily_discharge", "battery_total_discharge", "放电", "Discharge", "mdi:battery-arrow-down-outline", "discharge"],
];
const METRIC_KEYS = new Set([
  "battery_soc", ...POWER_METRICS.map(([key]) => key),
  ...ENERGY_METRICS.flatMap(([today, total]) => [today, total]),
]);
const BATTERY_STATUS = {
  charging: ["充电中", "Charging"],
  discharging: ["放电中", "Discharging"],
  idle: ["待机", "Idle"],
  unavailable: ["不可用", "Unavailable"],
};

const CARD_STYLES = `
  :host { display: block; }
  ha-card { color: var(--primary-text-color); overflow: hidden; }
  header { display: flex; align-items: center; justify-content: space-between; gap: 8px; padding: 16px 18px 10px; }
  h2 { margin: 0; font-size: 17px; font-weight: 650; line-height: 1.25; }
  .content { padding: 4px 18px 16px; }
  .power-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 96px), 1fr)); gap: 8px; }
  [data-tone="output"] { --metric-color: var(--info-color, #0288d1); }
  [data-tone="solar"] { --metric-color: var(--warning-color, #d78600); }
  [data-tone="battery"] { --metric-color: var(--success-color, #368549); }
  [data-tone="discharge"] { --metric-color: var(--accent-color, #477498); }
  .power-metric {
    display: flex; flex-direction: column; align-items: flex-start; gap: 6px;
    padding: 10px; min-width: 0; border-radius: 10px;
    border: 1px solid var(--divider-color);
    background: color-mix(in srgb, var(--metric-color) 6%, transparent);
  }
  ha-icon { --mdc-icon-size: 18px; color: var(--metric-color); flex-shrink: 0; }
  .metric-label, th { font-size: 12px; color: var(--secondary-text-color); }
  .power-reading { font-size: 22px; font-weight: 650; font-variant-numeric: tabular-nums; overflow-wrap: anywhere; }
  .power-unit { margin-inline-start: 3px; font-size: 12px; font-weight: 500; color: var(--secondary-text-color); }
  .battery-status, .history-link {
    display: inline-flex; align-items: center; gap: 5px; border-radius: 20px;
    padding: 3px 8px; font-size: 12px; line-height: 1.25;
    color: var(--primary-text-color); background: color-mix(in srgb, var(--indicator, var(--secondary-text-color)) 13%, transparent);
  }
  .battery-status::before {
    content: ""; width: 6px; height: 6px; border-radius: 50%;
    background: var(--indicator, var(--secondary-text-color)); flex-shrink: 0;
  }
  .battery-status[data-status="charging"] { --indicator: var(--success-color, #368549); }
  .battery-status[data-status="discharging"] { --indicator: var(--warning-color, #d78600); }
  .history-link { text-decoration: none; white-space: nowrap; }
  .history-link:hover { text-decoration: underline; }
  .history-plot {
    padding: 0; --ha-card-background: transparent;
    --ha-card-border-width: 0; --ha-card-box-shadow: none;
  }
  .history-plot:empty { min-height: 160px; }
  .history-error { margin: 0; padding: 12px 18px; color: var(--secondary-text-color); }
  table { width: 100%; border-collapse: collapse; table-layout: fixed; }
  th, td { padding: 10px 0; text-align: end; overflow-wrap: anywhere; }
  th:first-child { width: 38%; text-align: start; }
  thead th { padding-top: 4px; font-weight: 500; }
  tbody tr { border-top: 1px solid var(--divider-color); }
  tbody th { color: var(--primary-text-color); font-weight: 500; }
  .energy-label { display: flex; align-items: center; gap: 6px; }
  td { font-size: 15px; font-weight: 600; font-variant-numeric: tabular-nums; }
`;

function element(tag, className, value) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (value !== undefined) node.textContent = value;
  return node;
}

function batteryStatus(state) {
  const raw = state?.state?.trim();
  const power = raw ? Number(raw) : NaN;
  if (!Number.isFinite(power)) return "unavailable";
  if (power > 0) return "charging";
  return power < 0 ? "discharging" : "idle";
}

class ElecwayCard extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
  }

  setConfig(config) {
    const card = element("ha-card");
    this.header = element("header");
    this.header.append(element("h2", null, config.title));
    this.content = element("div", "content");
    card.append(this.header, this.content);
    this.shadowRoot.replaceChildren(element("style", null, CARD_STYLES), card);
  }

  getGridOptions() {
    return { columns: "full", rows: "auto" };
  }
}

class ElecwayLivePowerCard extends ElecwayCard {
  setConfig(config) {
    super.setConfig(config);
    this.content.classList.add("power-grid");
    this.readings = config.entities.map(({ entity, name, icon, tone, isBattery }) => {
      const tile = element("div", "power-metric");
      tile.dataset.tone = tone;
      const symbol = element("ha-icon");
      symbol.setAttribute("icon", icon);
      const reading = element("div", "power-reading");
      const value = element("span");
      const unit = element("span", "power-unit");
      reading.append(value, unit);
      tile.append(symbol, element("span", "metric-label", name), reading);
      const status = isBattery ? element("span", "battery-status") : null;
      if (status) tile.append(status);
      this.content.append(tile);
      return { entity, value, unit, status };
    });
  }

  set hass(hass) {
    for (const { entity, value, unit, status } of this.readings) {
      const state = hass.states[entity];
      const formatted = state ? hass.formatEntityState(state) : "—";
      const measure = state?.attributes.unit_of_measurement;
      const hasUnit = measure && formatted.endsWith(measure);
      value.textContent = hasUnit ? formatted.slice(0, -measure.length).trimEnd() : formatted;
      unit.textContent = hasUnit ? measure : "";
      if (status) {
        const mode = batteryStatus(state);
        status.dataset.status = mode;
        status.textContent = BATTERY_STATUS[mode][hass.language?.startsWith("zh") ? 0 : 1];
      }
    }
  }
}

class ElecwayEnergyCard extends ElecwayCard {
  setConfig(config) {
    super.setConfig(config);
    const table = element("table");
    const heading = table.createTHead().insertRow();
    for (const name of config.columns) {
      const cell = element("th", null, name);
      cell.scope = "col";
      heading.append(cell);
    }
    const body = table.createTBody();
    this.readings = config.groups.flatMap(({ name, icon, tone, today, total, values }) => {
      const row = body.insertRow();
      const label = element("th");
      label.scope = "row";
      const text = element("span", "energy-label");
      text.dataset.tone = tone;
      const symbol = element("ha-icon");
      symbol.setAttribute("icon", icon);
      text.append(symbol, element("span", null, name));
      label.append(text);
      row.append(label);
      const cols = values ?? [today, total];
      return cols.map((entity) => ({ entity, cell: row.insertCell() }));
    });
    this.content.append(table);
  }

  set hass(hass) {
    for (const { entity, cell } of this.readings) {
      const state = hass.states[entity];
      cell.textContent = state ? hass.formatEntityState(state) : "—";
    }
  }
}

class ElecwayPowerHistoryCard extends ElecwayCard {
  setConfig(config) {
    super.setConfig(config);
    this.graph = undefined;
    const plot = this.content;
    plot.classList.add("history-plot");
    const link = element("a", "history-link", `${config.period} ›`);
    const updateLink = () => {
      const query = new URLSearchParams({
        entity_id: config.entities.map(({ entity }) => entity).join(","),
        back: "1",
        start_date: new Date(Date.now() - config.hours_to_show * 3_600_000).toISOString(),
      });
      link.href = `/history?${query}`;
    };
    updateLink();
    link.addEventListener("click", updateLink);
    this.header.append(link);

    window.loadCardHelpers().then(({ createCardElement }) => {
      if (this.content !== plot) return;
      this.graph = createCardElement({
        type: "history-graph", hours_to_show: config.hours_to_show, entities: config.entities,
      });
      if (this.latestHass) this.graph.hass = this.latestHass;
      plot.replaceChildren(this.graph);
    }).catch(() => plot.replaceChildren(element("p", "history-error", config.unavailable)));
  }

  set hass(hass) {
    this.latestHass = hass;
    if (this.graph) this.graph.hass = hass;
  }
}

// Device names can contain Markdown or template syntax; render them as plain text.
function plainText(value) {
  return String(value ?? "").replace(/[&<>"'{}\x60*_\[\]\\#]/g,
    (character) => `&#${character.charCodeAt(0)};`);
}

function deviceIdentifier(device) {
  const pair = device.identifiers?.find(([domain]) => domain === "elecway");
  return pair ? String(pair[1] ?? "") : "";
}

function deviceKind(device) {
  const id = deviceIdentifier(device);
  if (id.startsWith("ct_")) return "ct";
  if (id.startsWith("plug_")) return "plug";
  return "storage";
}

function suffixMatch(uniqueId, suffix) {
  return typeof uniqueId === "string" && uniqueId.endsWith(`_${suffix}`);
}

function buildStorageView(device, deviceEntities, text) {
  const metrics = new Map();
  for (const entity of deviceEntities) {
    if (!entity.entity_id.startsWith("sensor.")) continue;
    const key = entity.translation_key ??
      (suffixMatch(entity.unique_id, "battery_soc") ? "battery_soc" : null);
    if (METRIC_KEYS.has(key)) metrics.set(key, entity.entity_id);
  }
  if (!metrics.size) return null;
  const power = POWER_METRICS.filter(([key]) => metrics.has(key))
    .map(([key, cn, en, icon, tone]) => ({
      entity: metrics.get(key), name: text(cn, en), icon, tone, isBattery: key === "battery_power",
    }));
  const energy = ENERGY_METRICS.map(([dailyKey, totalKey, cn, en, icon, tone]) => ({
    today: metrics.get(dailyKey), total: metrics.get(totalKey), name: text(cn, en), icon, tone,
  })).filter(({ today, total }) => today || total);
  const title = device.name_by_user || device.model || text("储能设备", "Storage device");
  const serial = device.serial_number || device.name_by_user || device.name || "Elecway";
  const liveCards = [{
    type: "markdown",
    content: `# ${plainText(serial)}\n\n${text("电池功率为负值时，表示正在放电。", "Negative battery power indicates discharging.")}`,
  }];
  const statsCards = [];
  if (metrics.has("battery_soc")) liveCards.push({
    type: "gauge", entity: metrics.get("battery_soc"),
    grid_options: { columns: "full" },
    name: text("电池电量", "Battery"), min: 0, max: 100, needle: true,
    severity: { red: 0, yellow: 20, green: 40 },
  });
  if (power.length) {
    liveCards.push({
      type: "custom:elecway-live-power", title: text("实时功率", "Live power"), entities: power,
    });
    statsCards.push({
      type: "custom:elecway-power-history", title: text("功率曲线", "Power history"),
      period: text("近 1 小时", "Last hour"),
      unavailable: text("无法加载功率曲线", "Power history unavailable"),
      hours_to_show: 1, entities: power.map(({ entity, name }) => ({ entity, name })),
    });
  }
  if (energy.length) statsCards.push({
    type: "custom:elecway-energy", title: text("电量统计", "Energy"),
    columns: [text("项目", "Metric"), text("今日", "Today"), text("累计", "Total")], groups: energy,
  });
  const sections = [{ type: "grid", cards: liveCards }];
  if (statsCards.length) sections.push({ type: "grid", cards: statsCards });
  return {
    title, path: device.id, icon: "mdi:home-battery",
    type: "sections", max_columns: 2, sections,
  };
}

function buildCtView(device, deviceEntities, text) {
  const bySuffix = (suffix) =>
    deviceEntities.find((e) => e.entity_id.startsWith("sensor.") && suffixMatch(e.unique_id, suffix))?.entity_id;
  // Keep the component index from ct_sensor.py so separate meters never share readings.
  const meters = [...new Set(deviceEntities
    .filter(e => e.entity_id.startsWith("sensor."))
    .map(e => e.unique_id?.match(/_(em1?:\d+)_/)?.[1])
    .filter(Boolean))].sort();
  const label = (meter, name) => meters.length > 1
    ? `${text("电表", "Meter")} ${Number(meter.split(":")[1]) + 1} · ${name}` : name;
  const pick = (specs) => meters.flatMap(meter => specs
    .map(([field, cn, en, icon, tone]) => ({
      entity: bySuffix(`${meter}_${field}`), name: label(meter, text(cn, en)), icon, tone,
    }))
    .filter(({ entity }) => entity));

  const isThreePhase = meters.some(meter => meter.startsWith("em:"));
  const liveEntities = isThreePhase
    ? pick([
        ["total_act_power", "总有功功率", "Total Active Power", "mdi:flash", "output"],
        ["total_current", "总电流", "Total Current", "mdi:current-ac", "solar"],
        ["a_act_power", "A 相功率", "Phase A Power", "mdi:alpha-a-circle-outline", "output"],
        ["b_act_power", "B 相功率", "Phase B Power", "mdi:alpha-b-circle-outline", "battery"],
        ["c_act_power", "C 相功率", "Phase C Power", "mdi:alpha-c-circle-outline", "discharge"],
        ["a_voltage", "A 相电压", "Phase A Voltage", "mdi:sine-wave", "solar"],
        ["b_voltage", "B 相电压", "Phase B Voltage", "mdi:sine-wave", "solar"],
        ["c_voltage", "C 相电压", "Phase C Voltage", "mdi:sine-wave", "solar"],
      ])
    : pick([
        ["act_power", "有功功率", "Active Power", "mdi:flash", "output"],
        ["voltage", "电压", "Voltage", "mdi:sine-wave", "solar"],
        ["current", "电流", "Current", "mdi:current-ac", "battery"],
        ["pf", "功率因数", "Power Factor", "mdi:angle-acute", "discharge"],
        ["freq", "频率", "Frequency", "mdi:waveform", "output"],
      ]);
  const temperature = bySuffix("temperature:0_tc");
  if (!isThreePhase && temperature && liveEntities.length) liveEntities.push({
    entity: temperature, name: text("温度", "Temperature"), icon: "mdi:thermometer", tone: "solar",
  });
  const historyEntities = isThreePhase
    ? pick([
        ["total_act_power", "总功率", "Total Power", "mdi:flash", "output"],
        ["a_act_power", "A 相", "Phase A", "mdi:flash", "solar"],
        ["b_act_power", "B 相", "Phase B", "mdi:flash", "battery"],
        ["c_act_power", "C 相", "Phase C", "mdi:flash", "discharge"],
      ])
    : pick([["act_power", "有功功率", "Active Power", "mdi:flash", "output"]]);

  if (!liveEntities.length && !historyEntities.length) return null;
  const serial = device.serial_number || device.name_by_user || device.name || "Elecway CT";
  const title = device.name_by_user || device.name || serial;
  const liveCards = [{
    type: "markdown",
    content: `# ${plainText(serial)}\n\n${text("功率为负值时，表示向电网馈电。", "Negative power indicates grid export.")}`,
  }];
  if (liveEntities.length) liveCards.push({
    type: "custom:elecway-live-power", title: text("实时电气参数", "Live readings"), entities: liveEntities,
  });

  const statsCards = [];
  if (historyEntities.length) statsCards.push({
    type: "custom:elecway-power-history", title: text("功率曲线", "Power history"),
    period: text("近 1 小时", "Last hour"),
    unavailable: text("无法加载功率曲线", "Power history unavailable"),
    hours_to_show: 1, entities: historyEntities.map(({ entity, name }) => ({ entity, name })),
  });

  const todayGen = bySuffix("root_todayGen");
  const totalGen = bySuffix("root_totalGen");
  const todayGrid = bySuffix("root_todayGridGen");
  const totalGrid = bySuffix("root_totalGridGen");
  if (todayGen || totalGen || todayGrid || totalGrid) {
    const groups = [
      { name: text("发电量", "Generation"), icon: "mdi:solar-power-variant-outline", tone: "solar", today: todayGen, total: totalGen },
      { name: text("馈网电量", "Grid export"), icon: "mdi:transmission-tower-export", tone: "battery", today: todayGrid, total: totalGrid },
    ].filter(({ today, total }) => today || total);
    if (groups.length) statsCards.push({
      type: "custom:elecway-energy", title: text("电量统计", "Energy"),
      columns: [text("项目", "Metric"), text("今日", "Today"), text("累计", "Total")], groups,
    });
  } else {
    const groups = meters.flatMap(meter => {
      const data = meter.replace(":", "data:");
      const unit = meter.startsWith("em1:") ? "_energy" : "";
      return [
        { name: label(meter, text("正向有功电量", "Import energy")), icon: "mdi:transmission-tower-import", tone: "output", values: [bySuffix(`${data}_total_act${unit}`)] },
        { name: label(meter, text("反向有功电量", "Export energy")), icon: "mdi:transmission-tower-export", tone: "battery", values: [bySuffix(`${data}_total_act_ret${unit}`)] },
      ];
    }).filter(({ values }) => values[0]);
    if (groups.length) statsCards.push({
      type: "custom:elecway-energy", title: text("电量统计", "Energy"),
      columns: [text("项目", "Metric"), text("累计", "Total")], groups,
    });
  }

  const sections = [{ type: "grid", cards: liveCards }];
  if (statsCards.length) sections.push({ type: "grid", cards: statsCards });
  return {
    title, path: device.id, icon: "mdi:meter-electric-outline",
    type: "sections", max_columns: 2, sections,
  };
}

function buildPlugView(device, deviceEntities, text) {
  const identifier = deviceIdentifier(device);
  const bySuffix = (prefix, suffix) =>
    deviceEntities.find((e) => e.entity_id.startsWith(prefix) && e.unique_id === `${identifier}_${suffix}`)?.entity_id;
  const relay = bySuffix("switch.", "relay");
  const liveEntities = [
    ["power", "实时功率", "Power", "mdi:flash", "output"],
    ["voltage", "电压", "Voltage", "mdi:sine-wave", "solar"],
    ["current", "电流", "Current", "mdi:current-ac", "battery"],
    ["power_factor", "功率因数", "Power Factor", "mdi:angle-acute", "discharge"],
    ["frequency", "频率", "Frequency", "mdi:waveform", "output"],
    ["temperature", "温度", "Temperature", "mdi:thermometer", "solar"],
  ].map(([suffix, cn, en, icon, tone]) => ({
    entity: bySuffix("sensor.", suffix), name: text(cn, en), icon, tone,
  })).filter(({ entity }) => entity);

  if (!relay && !liveEntities.length) return null;
  const serial = device.serial_number || device.name_by_user || device.name || "Elecway Plug";
  const title = device.name_by_user || device.name || serial;
  const liveCards = [{ type: "markdown", content: `# ${plainText(serial)}` }];
  if (relay) liveCards.push({
    type: "entities",
    entities: [{ entity: relay, name: text("继电器开关", "Relay switch") }],
  });
  if (liveEntities.length) liveCards.push({
    type: "custom:elecway-live-power", title: text("实时监测", "Live readings"), entities: liveEntities,
  });

  const statsCards = [];
  const powerEntity = bySuffix("sensor.", "power");
  if (powerEntity) statsCards.push({
    type: "custom:elecway-power-history", title: text("功率曲线", "Power history"),
    period: text("近 1 小时", "Last hour"),
    unavailable: text("无法加载功率曲线", "Power history unavailable"),
    hours_to_show: 1, entities: [{ entity: powerEntity, name: text("功率", "Power") }],
  });
  const imp = bySuffix("sensor.", "energy");
  const exp = bySuffix("sensor.", "export_energy");
  const groups = [
    { name: text("正向电量", "Import energy"), icon: "mdi:flash-outline", tone: "output", values: [imp] },
    { name: text("反向电量", "Export energy"), icon: "mdi:transmission-tower-export", tone: "battery", values: [exp] },
  ].filter(({ values }) => values[0]);
  if (groups.length) statsCards.push({
    type: "custom:elecway-energy", title: text("电量统计", "Energy"),
    columns: [text("项目", "Metric"), text("累计", "Total")], groups,
  });

  const sections = [{ type: "grid", cards: liveCards }];
  if (statsCards.length) sections.push({ type: "grid", cards: statsCards });
  return {
    title, path: device.id, icon: "mdi:power-socket-eu",
    type: "sections", max_columns: 2, sections,
  };
}

class ElecwayDashboardStrategy extends HTMLElement {
  static noEditor = true;

  static getCreateSuggestions(hass) {
    return {
      title: hass.language?.startsWith("zh") ? "Elecway 能源" : "Elecway Energy",
      icon: "mdi:lightning-bolt",
    };
  }

  static async generate(_config, hass) {
    const zh = hass.language?.startsWith("zh");
    const text = (cn, en) => zh ? cn : en;
    const [devices, entities] = await Promise.all([
      hass.callWS({ type: "config/device_registry/list" }),
      hass.callWS({ type: "config/entity_registry/list" }),
    ]);
    const entitiesByDevice = new Map();
    for (const entity of entities) {
      if (entity.platform !== "elecway" || entity.disabled_by || entity.hidden_by) continue;
      if (!entitiesByDevice.has(entity.device_id)) entitiesByDevice.set(entity.device_id, []);
      entitiesByDevice.get(entity.device_id).push(entity);
    }
    const views = devices
      .filter((device) => !device.disabled_by &&
        device.identifiers?.some(([domain]) => domain === "elecway") &&
        entitiesByDevice.has(device.id))
      .sort((a, b) => a.id.localeCompare(b.id))
      .map((device) => {
        const devEntities = entitiesByDevice.get(device.id);
        const kind = deviceKind(device);
        if (kind === "ct") return buildCtView(device, devEntities, text);
        if (kind === "plug") return buildPlugView(device, devEntities, text);
        return buildStorageView(device, devEntities, text);
      })
      .filter(Boolean);

    return {
      ...this.getCreateSuggestions(hass),
      views: views.length ? views : [{
        title: text("Elecway 设备", "Elecway devices"), path: "overview",
        cards: [{
          type: "markdown",
          content: text(
            "## 尚未找到 Elecway 设备\n请先添加 Elecway 集成，并确保传感器已启用且未隐藏，然后刷新页面。",
            "## No Elecway devices found\nAdd the Elecway integration and enable its sensors, ensure they are not hidden, then refresh this page.",
          ),
        }],
      }],
    };
  }
}

for (const [tag, component] of [
  ["elecway-live-power", ElecwayLivePowerCard],
  ["elecway-power-history", ElecwayPowerHistoryCard],
  ["elecway-energy", ElecwayEnergyCard],
  ["ll-strategy-dashboard-elecway", ElecwayDashboardStrategy],
]) {
  if (!customElements.get(tag)) customElements.define(tag, component);
}
window.customStrategies ??= [];
if (!window.customStrategies.some((item) =>
  item.type === "elecway" && item.strategyType === "dashboard")) {
  window.customStrategies.push({
    type: "elecway",
    strategyType: "dashboard",
    name: "Elecway Energy",
    description: "Automatically display Elecway storage, CT meters, and smart plugs",
  });
}
