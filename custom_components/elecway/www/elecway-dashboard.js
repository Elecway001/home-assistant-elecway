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
    this.readings = config.entities.map(({ entity, name, icon, tone }) => {
      const tile = element("div", "power-metric");
      tile.dataset.tone = tone;
      const symbol = element("ha-icon");
      symbol.setAttribute("icon", icon);
      const reading = element("div", "power-reading");
      const value = element("span");
      const unit = element("span", "power-unit");
      reading.append(value, unit);
      tile.append(symbol, element("span", "metric-label", name), reading);
      const status = tone === "battery" ? element("span", "battery-status") : null;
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
    this.readings = config.groups.flatMap(({ name, icon, tone, today, total }) => {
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
      return [today, total].map((entity) => ({ entity, cell: row.insertCell() }));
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

class ElecwayDashboardStrategy extends HTMLElement {
  static noEditor = true;

  static getCreateSuggestions(hass) {
    return {
      title: hass.language?.startsWith("zh") ? "Elecway 储能" : "Elecway Storage",
      icon: "mdi:home-battery",
    };
  }

  static async generate(_config, hass) {
    const zh = hass.language?.startsWith("zh");
    const text = (cn, en) => zh ? cn : en;
    const [devices, entities] = await Promise.all([
      hass.callWS({ type: "config/device_registry/list" }),
      hass.callWS({ type: "config/entity_registry/list" }),
    ]);
    const byDevice = new Map();
    for (const entity of entities) {
      if (entity.platform !== "elecway" || entity.disabled_by || entity.hidden_by ||
          !entity.entity_id.startsWith("sensor.")) continue;
      // The battery device class supplies the name in 1.0.1 without a translation key.
      const key = entity.translation_key ??
        (entity.unique_id?.endsWith("_battery_soc") ? "battery_soc" : null);
      if (!METRIC_KEYS.has(key)) continue;
      if (!byDevice.has(entity.device_id)) byDevice.set(entity.device_id, new Map());
      byDevice.get(entity.device_id).set(key, entity.entity_id);
    }
    const views = devices
      .filter((device) => !device.disabled_by &&
        device.identifiers?.some(([domain]) => domain === "elecway") &&
        byDevice.has(device.id))
      .sort((a, b) => a.id.localeCompare(b.id))
      .map((device) => {
        const metrics = byDevice.get(device.id);
        const power = POWER_METRICS.filter(([key]) => metrics.has(key))
          .map(([key, cn, en, icon, tone]) => ({ entity: metrics.get(key), name: text(cn, en), icon, tone }));
        const energy = ENERGY_METRICS.map(([dailyKey, totalKey, cn, en, icon, tone]) => ({
          today: metrics.get(dailyKey), total: metrics.get(totalKey), name: text(cn, en), icon, tone,
        })).filter(({ today, total }) => today || total);
        const title = device.model || text("储能设备", "Storage device");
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
      });

    return {
      ...this.getCreateSuggestions(hass),
      views: views.length ? views : [{
        title: text("储能设备", "Storage devices"), path: "overview",
        cards: [{
          type: "markdown",
          content: text(
            "## 尚未找到 Elecway 储能设备\n请先添加 Elecway 集成，并确保传感器已启用且未隐藏，然后刷新页面。",
            "## No Elecway storage devices found\nAdd the Elecway integration and enable its sensors, ensure they are not hidden, then refresh this page.",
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
    name: "Elecway Storage",
    description: "Automatically display Elecway storage devices",
  });
}
