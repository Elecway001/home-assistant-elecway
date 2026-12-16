const assert = require("node:assert/strict");
const test = require("node:test");

global.HTMLElement = class {};
global.window = {};
const components = new Map();
global.customElements = {
  get: tag => components.get(tag),
  define: (tag, component) => components.set(tag, component),
};
require("../custom_components/elecway/www/elecway-dashboard.js");
const strategy = components.get("ll-strategy-dashboard-elecway");

for (const { fields, live, history, energy } of [
  {
    fields: ["em1:0_act_power", "temperature:0_tc", "em1data:0_total_act_energy"],
    live: [0, 1], history: [0], energy: [2],
  },
  {
    fields: ["em:0_total_act_power", "em:0_a_voltage", "emdata:0_total_act",
      "em:1_a_act_power", "emdata:1_total_act_ret"],
    live: [0, 1, 3], history: [0, 3], energy: [2, 4],
  },
]) {
  test(`dashboard includes CT readings for ${fields[0]} alongside storage and plug`, async () => {
    const registry = { storage: ["battery_soc"], ct_meter: fields, plug_outlet: ["power"] };
    const devices = Object.keys(registry).map(id => ({ id, identifiers: [["elecway", id]] }));
    const entities = devices.flatMap(({ id }) => registry[id].map((field, i) => ({
      platform: "elecway", device_id: id, unique_id: `${id}_${field}`, entity_id: `sensor.${id}_${i}`,
    })));
    const { views } = await strategy.generate({}, {
      callWS: ({ type }) => type === "config/device_registry/list" ? devices : entities,
    });
    assert.deepEqual(views.map(view => view.path), ["ct_meter", "plug_outlet", "storage"]);
    const cards = views[0].sections.flatMap(section => section.cards);
    const readings = type => cards.filter(card => card.type === type)
      .flatMap(card => card.entities.map(item => item.entity));
    const ids = indices => indices.map(i => `sensor.ct_meter_${i}`);
    assert.deepEqual(readings("custom:elecway-live-power"), ids(live));
    assert.deepEqual(readings("custom:elecway-power-history"), ids(history));
    const stats = cards.find(card => card.type === "custom:elecway-energy");
    assert.deepEqual(stats.groups.flatMap(group => group.values), ids(energy));
  });
}

for (const disabled of [false, true]) {
  test(`plug export precedes import, import disabled = ${disabled}`, async () => {
    const id = "plug_SP_01";
    const devices = [{ id, identifiers: [["elecway", id]] }];
    const entities = ["power", "export_energy", "energy"].map(field => ({
      platform: "elecway", device_id: id, unique_id: `${id}_${field}`,
      entity_id: `sensor.${field}`, disabled_by: disabled && field === "energy" ? "user" : null,
    }));
    const { views } = await strategy.generate({}, {
      callWS: ({ type }) => type === "config/device_registry/list" ? devices : entities,
    });
    const stats = views[0].sections.flatMap(section => section.cards)
      .find(card => card.type === "custom:elecway-energy");
    const expected = [["Export energy", "sensor.export_energy"]];
    if (!disabled) expected.unshift(["Import energy", "sensor.energy"]);
    assert.deepEqual(stats.groups.map(group => [group.name, ...group.values]), expected);
  });
}
