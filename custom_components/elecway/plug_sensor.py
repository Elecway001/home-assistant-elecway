"""Actual power and energy measurements from Switch.GetStatus."""
from homeassistant.components.sensor import SensorDeviceClass, SensorEntity, SensorStateClass
from homeassistant.helpers.update_coordinator import CoordinatorEntity

FIELDS = (
    ("voltage", "Voltage", ("voltage",), "V", SensorDeviceClass.VOLTAGE),
    ("current", "Current", ("current",), "A", SensorDeviceClass.CURRENT),
    ("power", "Power", ("apower",), "W", SensorDeviceClass.POWER),
    ("power_factor", "Power Factor", ("pf",), None, None),
    ("frequency", "Frequency", ("freq",), "Hz", SensorDeviceClass.FREQUENCY),
    ("energy", "Import Energy", ("aenergy", "total"), "kWh", SensorDeviceClass.ENERGY),
    ("export_energy", "Export Energy", ("ret_aenergy", "total"), "kWh", SensorDeviceClass.ENERGY),
    ("temperature", "Temperature", ("temperature", "tC"), "°C", SensorDeviceClass.TEMPERATURE),
)


class ElecwayPlugSensor(CoordinatorEntity, SensorEntity):
    _attr_has_entity_name = True

    def __init__(self, coordinator, field):
        super().__init__(coordinator)
        key, name, self._path, unit, device_class = field
        self._attr_unique_id = f"plug_{coordinator.serial}_{key}"
        self._attr_name = name
        self._attr_device_info = coordinator.device_info
        self._attr_native_unit_of_measurement = unit
        self._attr_device_class = device_class
        self._attr_state_class = (SensorStateClass.TOTAL_INCREASING
                                  if device_class == SensorDeviceClass.ENERGY
                                  else SensorStateClass.MEASUREMENT)

    @property
    def native_value(self):
        value = self.coordinator.data
        for key in self._path:
            if not isinstance(value, dict):
                return None
            value = value.get(key)
        return value if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def async_setup_plug_sensors(coordinator, async_add_entities):
    # Create optional fields too: firmware omits pf when zero and can add
    # temperature later. Missing fields remain unknown rather than invented.
    async_add_entities(ElecwayPlugSensor(coordinator, field) for field in FIELDS)
