"""Sensors for Elecway CT meters."""

from __future__ import annotations

from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorStateClass,
)
from homeassistant.const import EntityCategory
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .ct_coordinator import ElecwayCtConfigEntry, ElecwayCtCoordinator

PHASE_LABELS = {"a": "Phase A", "b": "Phase B", "c": "Phase C"}

EM_PHASE_FIELDS: tuple[
    tuple[str, str, str | None, Any, Any, int | None], ...
] = (
    ("voltage", "Voltage", "V", SensorDeviceClass.VOLTAGE, SensorStateClass.MEASUREMENT, 1),
    ("current", "Current", "A", SensorDeviceClass.CURRENT, SensorStateClass.MEASUREMENT, 2),
    ("act_power", "Active Power", "W", SensorDeviceClass.POWER, SensorStateClass.MEASUREMENT, 1),
    ("aprt_power", "Apparent Power", "VA", SensorDeviceClass.APPARENT_POWER, SensorStateClass.MEASUREMENT, 1),
    ("react_power", "Reactive Power", "var", SensorDeviceClass.REACTIVE_POWER, SensorStateClass.MEASUREMENT, 1),
    ("pf", "Power Factor", None, None, SensorStateClass.MEASUREMENT, 2),
    ("freq", "Frequency", "Hz", SensorDeviceClass.FREQUENCY, SensorStateClass.MEASUREMENT, 2),
)

EM_TOTAL_FIELDS: tuple[
    tuple[str, str, str, Any, Any, int | None], ...
] = (
    ("total_current", "Total Current", "A", SensorDeviceClass.CURRENT, SensorStateClass.MEASUREMENT, 2),
    ("total_act_power", "Total Active Power", "W", SensorDeviceClass.POWER, SensorStateClass.MEASUREMENT, 1),
    ("total_aprt_power", "Total Apparent Power", "VA", SensorDeviceClass.APPARENT_POWER, SensorStateClass.MEASUREMENT, 1),
    ("total_react_power", "Total Reactive Power", "var", SensorDeviceClass.REACTIVE_POWER, SensorStateClass.MEASUREMENT, 1),
)

EMDATA_PHASE_FIELDS: tuple[tuple[str, str, int | None], ...] = (
    ("total_act_energy", "Import Energy", 3),
    ("total_act_ret_energy", "Export Energy", 3),
)

ROOT_ENERGY_FIELDS: tuple[tuple[str, str, Any, int], ...] = (
    ("todayGen", "Today Generation", SensorStateClass.TOTAL_INCREASING, 3),
    ("totalGen", "Total Generation", SensorStateClass.TOTAL_INCREASING, 3),
    ("todayGridGen", "Today Grid Export", SensorStateClass.TOTAL_INCREASING, 3),
    ("totalGridGen", "Total Grid Export", SensorStateClass.TOTAL_INCREASING, 3),
)


class ElecwayCtSensor(CoordinatorEntity[ElecwayCtCoordinator], SensorEntity):
    """A sensor backed by a real three-phase or single-channel meter field."""

    _attr_has_entity_name = True

    def __init__(
        self,
        coordinator: ElecwayCtCoordinator,
        *,
        key: str,
        name: str,
        component_key: str | None,
        sub_key: str,
        unit: str | None = None,
        device_class: Any = None,
        state_class: Any = None,
        precision: int | None = None,
        entity_category: EntityCategory | None = None,
        enabled_default: bool = True,
    ) -> None:
        super().__init__(coordinator)
        self._component_key = component_key
        self._sub_key = sub_key
        self._attr_unique_id = f"ct_{coordinator.mac.lower()}_{key}"
        self._attr_name = name
        self._attr_device_info = coordinator.device_info
        self._attr_native_unit_of_measurement = unit
        self._attr_device_class = device_class
        self._attr_state_class = state_class
        if precision is not None:
            self._attr_suggested_display_precision = precision
        if entity_category is not None:
            self._attr_entity_category = entity_category
        self._attr_entity_registry_enabled_default = enabled_default

    @property
    def available(self) -> bool:
        if not super().available or self.coordinator.data is None:
            return False
        if self._component_key is None:
            return True
        return isinstance(self.coordinator.data.get(self._component_key), dict)

    @property
    def native_value(self) -> Any:
        data = self.coordinator.data
        if not isinstance(data, dict):
            return None
        if self._component_key is None:
            raw = data.get(self._sub_key)
        else:
            component = data.get(self._component_key)
            if not isinstance(component, dict):
                return None
            raw = component.get(self._sub_key)
        if raw is None or isinstance(raw, (dict, list, bool)):
            return None
        if isinstance(raw, (int, float)):
            return raw
        return str(raw)


def build_ct_entities(coordinator: ElecwayCtCoordinator) -> list[ElecwayCtSensor]:
    """Build all CT meter entities from the initial status payload."""
    status = coordinator.data if isinstance(coordinator.data, dict) else {}
    entities: list[ElecwayCtSensor] = []

    if isinstance(status.get("em1:0"), dict):
        # EM1 reports one channel, without the a_/b_/c_ field prefixes.
        for field, label, unit, device_class, state_class, precision in EM_PHASE_FIELDS:
            if field == "react_power":
                continue  # Not implemented by the single-channel firmware.
            entities.append(
                ElecwayCtSensor(
                    coordinator,
                    key=f"em1:0_{field}",
                    name=label,
                    component_key="em1:0",
                    sub_key=field,
                    unit=unit,
                    device_class=device_class,
                    state_class=state_class,
                    precision=precision,
                )
            )
    if isinstance(status.get("em1data:0"), dict):
        for field, label, precision in EMDATA_PHASE_FIELDS:
            entities.append(
                ElecwayCtSensor(
                    coordinator,
                    key=f"em1data:0_{field}",
                    name=label,
                    component_key="em1data:0",
                    sub_key=field,
                    unit="kWh",
                    device_class=SensorDeviceClass.ENERGY,
                    state_class=SensorStateClass.TOTAL_INCREASING,
                    precision=precision,
                )
            )

    for component_key in sorted(key for key in status if key.startswith("em:")):
        meter_number = int(component_key.split(":", 1)[1]) + 1
        meter_label = f"Meter {meter_number}"
        for phase, phase_label in PHASE_LABELS.items():
            for field, label, unit, device_class, state_class, precision in EM_PHASE_FIELDS:
                entities.append(
                    ElecwayCtSensor(
                        coordinator,
                        key=f"{component_key}_{phase}_{field}",
                        name=f"{meter_label} {phase_label} {label}",
                        component_key=component_key,
                        sub_key=f"{phase}_{field}",
                        unit=unit,
                        device_class=device_class,
                        state_class=state_class,
                        precision=precision,
                    )
                )
        for field, label, unit, device_class, state_class, precision in EM_TOTAL_FIELDS:
            entities.append(
                ElecwayCtSensor(
                    coordinator,
                    key=f"{component_key}_{field}",
                    name=f"{meter_label} {label}",
                    component_key=component_key,
                    sub_key=field,
                    unit=unit,
                    device_class=device_class,
                    state_class=state_class,
                    precision=precision,
                )
            )

    for component_key in sorted(
        key for key in status if key.startswith("emdata:")
    ):
        meter_number = int(component_key.split(":", 1)[1]) + 1
        meter_label = f"Meter {meter_number}"
        for phase, phase_label in PHASE_LABELS.items():
            for field, label, precision in EMDATA_PHASE_FIELDS:
                entities.append(
                    ElecwayCtSensor(
                        coordinator,
                        key=f"{component_key}_{phase}_{field}",
                        name=f"{meter_label} {phase_label} {label}",
                        component_key=component_key,
                        sub_key=f"{phase}_{field}",
                        unit="kWh",
                        device_class=SensorDeviceClass.ENERGY,
                        state_class=SensorStateClass.TOTAL_INCREASING,
                        precision=precision,
                    )
                )
        for field, label in (
            ("total_act", "Total Import Energy"),
            ("total_act_ret", "Total Export Energy"),
        ):
            entities.append(
                ElecwayCtSensor(
                    coordinator,
                    key=f"{component_key}_{field}",
                    name=f"{meter_label} {label}",
                    component_key=component_key,
                    sub_key=field,
                    unit="kWh",
                    device_class=SensorDeviceClass.ENERGY,
                    state_class=SensorStateClass.TOTAL_INCREASING,
                    precision=3,
                )
            )

    for component_key in sorted(
        key for key in status if key.startswith("temperature:")
    ):
        index = int(component_key.split(":", 1)[1])
        name = "Temperature" if index == 0 else f"Temperature {index + 1}"
        entities.append(
            ElecwayCtSensor(
                coordinator,
                key=f"{component_key}_tc",
                name=name,
                component_key=component_key,
                sub_key="tC",
                unit="°C",
                device_class=SensorDeviceClass.TEMPERATURE,
                state_class=SensorStateClass.MEASUREMENT,
                precision=1,
            )
        )

    for key, label, state_class, precision in ROOT_ENERGY_FIELDS:
        if key not in status:
            continue
        entities.append(
            ElecwayCtSensor(
                coordinator,
                key=f"root_{key}",
                name=label,
                component_key=None,
                sub_key=key,
                unit="kWh",
                device_class=SensorDeviceClass.ENERGY,
                state_class=state_class,
                precision=precision,
            )
        )

    if isinstance(status.get("sys"), dict):
        entities.extend(
            [
                ElecwayCtSensor(
                    coordinator,
                    key="sys_uptime",
                    name="Uptime",
                    component_key="sys",
                    sub_key="uptime",
                    unit="s",
                    device_class=SensorDeviceClass.DURATION,
                    state_class=SensorStateClass.TOTAL_INCREASING,
                    precision=0,
                    entity_category=EntityCategory.DIAGNOSTIC,
                    enabled_default=False,
                ),
                ElecwayCtSensor(
                    coordinator,
                    key="sys_ram_free",
                    name="Free RAM",
                    component_key="sys",
                    sub_key="ram_free",
                    unit="B",
                    device_class=SensorDeviceClass.DATA_SIZE,
                    state_class=SensorStateClass.MEASUREMENT,
                    precision=0,
                    entity_category=EntityCategory.DIAGNOSTIC,
                    enabled_default=False,
                ),
            ]
        )

    if isinstance(status.get("wifi"), dict):
        entities.extend(
            [
                ElecwayCtSensor(
                    coordinator,
                    key="wifi_rssi",
                    name="WiFi RSSI",
                    component_key="wifi",
                    sub_key="rssi",
                    unit="dBm",
                    device_class=SensorDeviceClass.SIGNAL_STRENGTH,
                    state_class=SensorStateClass.MEASUREMENT,
                    precision=0,
                    entity_category=EntityCategory.DIAGNOSTIC,
                ),
                ElecwayCtSensor(
                    coordinator,
                    key="wifi_ssid",
                    name="WiFi SSID",
                    component_key="wifi",
                    sub_key="ssid",
                    entity_category=EntityCategory.DIAGNOSTIC,
                    enabled_default=False,
                ),
                ElecwayCtSensor(
                    coordinator,
                    key="wifi_sta_ip",
                    name="IP Address",
                    component_key="wifi",
                    sub_key="sta_ip",
                    entity_category=EntityCategory.DIAGNOSTIC,
                    enabled_default=False,
                ),
            ]
        )

    return entities


def async_setup_ct_entry(
    coordinator: ElecwayCtCoordinator,
    entry: ElecwayCtConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up CT sensors and register newly appearing components."""
    added: set[str] = set()
    last_components: tuple[str, ...] | None = None
    root_keys = {field[0] for field in ROOT_ENERGY_FIELDS}

    def _add_new_entities() -> None:
        nonlocal last_components
        status = coordinator.data
        if not isinstance(status, dict):
            return
        components = tuple(
            sorted(
                key
                for key, value in status.items()
                if (
                    (
                        key.startswith(("em:", "emdata:", "em1:", "em1data:", "temperature:"))
                        or key in {"sys", "wifi"}
                    )
                    and isinstance(value, dict)
                )
                or (key in root_keys and value is not None)
            )
        )
        if components == last_components:
            return
        last_components = components
        new_entities: list[ElecwayCtSensor] = []
        for entity in build_ct_entities(coordinator):
            unique_id = entity.unique_id
            if unique_id is None or unique_id in added:
                continue
            added.add(unique_id)
            new_entities.append(entity)
        if new_entities:
            async_add_entities(new_entities)

    _add_new_entities()
    entry.async_on_unload(coordinator.async_add_listener(_add_new_entities))
