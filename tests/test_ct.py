"""Test Elecway CT meter config flow and sensors."""

from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from pytest_homeassistant.common import MockConfigEntry

from homeassistant.config_entries import ConfigEntryState, SOURCE_USER
from homeassistant.const import CONF_HOST, CONF_MODEL, CONF_PORT, STATE_UNAVAILABLE
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import device_registry as dr, entity_registry as er

from custom_components.elecway.const import (
    CONF_DEVICE_ID,
    CONF_DEVICE_TYPE,
    CONF_FW_ID,
    CONF_MAC,
    CONF_SUBNET,
    CONF_SW_VERSION,
    CT_MANUAL_OPTION,
    CT_SCAN_OPTION,
    DEVICE_TYPE_CT,
)
from custom_components.elecway.ct_api import (
    ElecwayCtApiError,
    ElecwayCtConnectionError,
)

MAC = "AABBCCDDEEFF"
INFO = {
    "name": None,
    "id": "elecway-3ct150-aabbccddeeff",
    "mac": MAC,
    "model": "ELECWAY-3CT150",
    "gen": 2,
    "ver": "1018",
    "fw_id": "20250511-001/1.0.0-release",
    "auth_en": False,
}


def _em_block(idx: int) -> dict:
    out: dict = {"id": idx}
    for phase in ("a", "b", "c"):
        out.update(
            {
                f"{phase}_current": 1.23,
                f"{phase}_voltage": 230.5,
                f"{phase}_act_power": 280.1,
                f"{phase}_aprt_power": 300.0,
                f"{phase}_react_power": 50.0,
                f"{phase}_pf": 0.93,
                f"{phase}_freq": 50.0,
                f"{phase}_cf_cnt": 100,
            }
        )
    out.update(
        {
            "n_current": None,
            "total_current": 3.69,
            "total_act_power": 840.3,
            "total_aprt_power": 900.0,
            "total_react_power": 150.0,
        }
    )
    return out


def _emdata_block(idx: int) -> dict:
    out: dict = {"id": idx}
    for phase in ("a", "b", "c"):
        out[f"{phase}_total_act_energy"] = 100.0 + idx
        out[f"{phase}_total_act_ret_energy"] = 5.0 + idx
    out.update({"total_act": 300.0 + idx, "total_act_ret": 15.0 + idx})
    return out


STATUS = {
    "sys": {
        "mac": "AABBCCDDEEFF",
        "uptime": 12345,
        "ram_free": 150000,
        "fs_free": 900000,
    },
    "wifi": {"sta_ip": "192.0.2.30", "status": "got ip", "ssid": "test", "rssi": -55},
    "em:0": _em_block(0),
    "em:1": _em_block(1),
    "emdata:0": _emdata_block(0),
    "emdata:1": _emdata_block(1),
    "temperature:0": {"id": 0, "tC": 36.5, "tF": 97.7},
    "todayGen": 1.5,
    "totalGen": 301.0,
    "todayGridGen": 0.2,
    "totalGridGen": 15.0,
}


@pytest.fixture
def ct_client() -> MagicMock:
    """Mock the CT HTTP RPC client."""
    with patch(
        "custom_components.elecway.config_flow.ElecwayCtClient", autospec=True
    ) as flow_factory, patch(
        "custom_components.elecway.ElecwayCtClient", autospec=True
    ) as setup_factory:
        client = setup_factory.return_value
        client.async_get_device_info = AsyncMock(return_value=INFO)
        client.async_get_status = AsyncMock(return_value=STATUS)
        flow_factory.return_value = client
        yield client


async def test_ct_manual_success(
    hass: HomeAssistant,
    ct_client: MagicMock,
    mock_discover: AsyncMock,
    mock_setup_entry: AsyncMock,
) -> None:
    """Add a CT meter manually by IP address."""
    result = await hass.config_entries.flow.async_init(
        "elecway", context={"source": SOURCE_USER}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "user"
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"device": CT_MANUAL_OPTION}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "ct"
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_HOST: "192.0.2.30", CONF_PORT: 80}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["result"].unique_id == f"ct_{MAC}"
    assert result["result"].data[CONF_DEVICE_TYPE] == DEVICE_TYPE_CT
    assert result["result"].data[CONF_MAC] == MAC
    ct_client.async_get_device_info.assert_awaited_once()


@pytest.mark.parametrize(
    ("error", "expected"),
    [
        pytest.param(ElecwayCtConnectionError("offline"), "cannot_connect", id="offline"),
        pytest.param(ElecwayCtApiError("bad response"), "invalid_response", id="api"),
    ],
)
async def test_ct_manual_errors(
    hass: HomeAssistant,
    ct_client: MagicMock,
    mock_discover: AsyncMock,
    error: Exception,
    expected: str,
) -> None:
    """Show form errors when a CT meter cannot be validated."""
    ct_client.async_get_device_info.side_effect = error
    result = await hass.config_entries.flow.async_init(
        "elecway", context={"source": SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"device": CT_MANUAL_OPTION}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_HOST: "192.0.2.30", CONF_PORT: 80}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": expected}


async def test_ct_invalid_model(
    hass: HomeAssistant, ct_client: MagicMock, mock_discover: AsyncMock
) -> None:
    """Reject devices that do not identify as an Elecway CT meter."""
    ct_client.async_get_device_info.return_value = {**INFO, "model": "OTHER"}
    result = await hass.config_entries.flow.async_init(
        "elecway", context={"source": SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"device": CT_MANUAL_OPTION}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_HOST: "192.0.2.30", CONF_PORT: 80}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "invalid_response"}


@pytest.fixture
def ct_entry() -> MockConfigEntry:
    """Provide a configured CT meter entry."""
    return MockConfigEntry(
        domain="elecway",
        title=f"Elecway CT {MAC}",
        unique_id=f"ct_{MAC}",
        data={
            CONF_DEVICE_TYPE: DEVICE_TYPE_CT,
            CONF_HOST: "192.0.2.30",
            CONF_PORT: 80,
            CONF_MAC: MAC,
            CONF_MODEL: "ELECWAY-3CT150",
            CONF_DEVICE_ID: "elecway-3ct150-aabbccddeeff",
            CONF_SW_VERSION: "1018",
            CONF_FW_ID: "20250511-001/1.0.0-release",
        },
    )


async def test_ct_sensors_and_availability(
    hass: HomeAssistant,
    ct_client: MagicMock,
    ct_entry: MockConfigEntry,
    entity_registry: er.EntityRegistry,
    device_registry: dr.DeviceRegistry,
) -> None:
    """Create CT sensors with values and recover availability after errors."""
    ct_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(ct_entry.entry_id)
    await hass.async_block_till_done()
    assert ct_entry.state is ConfigEntryState.LOADED

    entities = er.async_entries_for_config_entry(
        entity_registry, ct_entry.entry_id
    )
    assert len(entities) == 76
    assert all(entity.original_name != "Free Filesystem" for entity in entities)

    voltage = hass.states.get(
        "sensor.elecway_ct_aabbccddeeff_meter_1_phase_a_voltage"
    )
    assert voltage is not None
    assert voltage.state == "230.5"
    assert voltage.attributes["unit_of_measurement"] == "V"
    temperature = hass.states.get("sensor.elecway_ct_aabbccddeeff_temperature")
    assert temperature is not None and temperature.state == "36.5"
    generation = hass.states.get(
        "sensor.elecway_ct_aabbccddeeff_total_generation"
    )
    assert generation is not None and generation.state == "301.0"
    today_generation = hass.states.get(
        "sensor.elecway_ct_aabbccddeeff_today_generation"
    )
    assert today_generation is not None
    assert today_generation.attributes["state_class"] == "total_increasing"
    today_grid = hass.states.get(
        "sensor.elecway_ct_aabbccddeeff_today_grid_export"
    )
    assert today_grid is not None
    assert today_grid.attributes["state_class"] == "total_increasing"

    device = device_registry.async_get_device_by_identifier(
        ("elecway", f"ct_{MAC}"), ct_entry.entry_id
    )
    assert device is not None
    assert device.model == "ELECWAY-3CT150"

    coordinator = ct_entry.runtime_data
    ct_client.async_get_status.side_effect = ElecwayCtConnectionError("offline")
    await coordinator.async_refresh()
    await hass.async_block_till_done()
    assert (
        hass.states.get(
            "sensor.elecway_ct_aabbccddeeff_meter_1_phase_a_voltage"
        ).state
        == STATE_UNAVAILABLE
    )

    ct_client.async_get_status.side_effect = None
    await coordinator.async_refresh()
    await hass.async_block_till_done()
    assert (
        hass.states.get(
            "sensor.elecway_ct_aabbccddeeff_meter_1_phase_a_voltage"
        ).state
        == "230.5"
    )

async def test_ct_daily_energy_reset(
    hass: HomeAssistant,
    ct_client: MagicMock,
    ct_entry: MockConfigEntry,
) -> None:
    """Daily energy sensors stay total_increasing when the device resets at midnight."""
    ct_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(ct_entry.entry_id)
    await hass.async_block_till_done()
    today = "sensor.elecway_ct_aabbccddeeff_today_generation"
    assert hass.states.get(today).attributes["state_class"] == "total_increasing"
    assert float(hass.states.get(today).state) == 1.5

    ct_client.async_get_status.return_value = {
        **STATUS,
        "todayGen": 0.0,
        "todayGridGen": 0.0,
    }
    await ct_entry.runtime_data.async_refresh()
    await hass.async_block_till_done()
    assert float(hass.states.get(today).state) == 0.0
    assert hass.states.get(today).attributes["state_class"] == "total_increasing"


async def test_ct_identity_mismatch_on_setup(
    hass: HomeAssistant,
    ct_client: MagicMock,
    ct_entry: MockConfigEntry,
) -> None:
    """Refuse setup when the configured IP now belongs to another meter."""
    ct_client.async_get_device_info.return_value = {**INFO, "mac": "112233445566"}
    ct_entry.add_to_hass(hass)
    assert not await hass.config_entries.async_setup(ct_entry.entry_id)
    assert ct_entry.state is ConfigEntryState.SETUP_RETRY
    ct_client.async_get_status.assert_not_awaited()


async def test_ct_identity_mismatch_after_reconnect(
    hass: HomeAssistant,
    ct_client: MagicMock,
    ct_entry: MockConfigEntry,
) -> None:
    """Reject another meter's status after a disconnect and recover when identity matches."""
    ct_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(ct_entry.entry_id)
    await hass.async_block_till_done()
    coordinator = ct_entry.runtime_data
    voltage_id = "sensor.elecway_ct_aabbccddeeff_meter_1_phase_a_voltage"
    assert hass.states.get(voltage_id).state == "230.5"

    ct_client.async_get_status.side_effect = ElecwayCtConnectionError("offline")
    await coordinator.async_refresh()
    await hass.async_block_till_done()
    assert hass.states.get(voltage_id).state == STATE_UNAVAILABLE

    ct_client.async_get_status.side_effect = None
    ct_client.async_get_status.return_value = {
        **STATUS,
        "em:0": {**STATUS["em:0"], "a_voltage": 999.9},
    }
    ct_client.async_get_device_info.return_value = {**INFO, "mac": "112233445566"}
    await coordinator.async_refresh()
    await hass.async_block_till_done()
    assert hass.states.get(voltage_id).state == STATE_UNAVAILABLE
    assert coordinator.data["em:0"]["a_voltage"] == 230.5

    ct_client.async_get_device_info.return_value = INFO
    await coordinator.async_refresh()
    await hass.async_block_till_done()
    assert hass.states.get(voltage_id).state == "999.9"


async def test_ct_incomplete_initial_status_retries(
    hass: HomeAssistant,
    ct_client: MagicMock,
    ct_entry: MockConfigEntry,
    entity_registry: er.EntityRegistry,
) -> None:
    """Unavailable meter components at first refresh cause setup retry, not partial entities."""
    ct_client.async_get_status.return_value = {
        "sys": STATUS["sys"],
        "wifi": STATUS["wifi"],
    }
    ct_entry.add_to_hass(hass)
    assert not await hass.config_entries.async_setup(ct_entry.entry_id)
    assert ct_entry.state is ConfigEntryState.SETUP_RETRY
    assert not er.async_entries_for_config_entry(entity_registry, ct_entry.entry_id)


async def test_ct_late_component_registers_entity(
    hass: HomeAssistant,
    ct_client: MagicMock,
    ct_entry: MockConfigEntry,
    entity_registry: er.EntityRegistry,
) -> None:
    """A component that appears after setup still receives its entity."""
    ct_client.async_get_status.return_value = {
        key: value for key, value in STATUS.items() if key != "temperature:0"
    }
    ct_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(ct_entry.entry_id)
    await hass.async_block_till_done()
    assert len(er.async_entries_for_config_entry(entity_registry, ct_entry.entry_id)) == 75

    ct_client.async_get_status.return_value = STATUS
    await ct_entry.runtime_data.async_refresh()
    await hass.async_block_till_done()
    temperature = hass.states.get("sensor.elecway_ct_aabbccddeeff_temperature")
    assert temperature is not None and temperature.state == "36.5"
    assert len(er.async_entries_for_config_entry(entity_registry, ct_entry.entry_id)) == 76

async def test_ct_scan_success(
    hass: HomeAssistant,
    mock_discover: AsyncMock,
    mock_setup_entry: AsyncMock,
) -> None:
    """Scan a subnet, list found CT meters and add the selected one."""
    scan_mock = AsyncMock(
        return_value={
            MAC: {"info": INFO, "host": "192.0.2.30", "port": 80}
        }
    )
    with patch(
        "custom_components.elecway.config_flow.async_discover_ct", scan_mock
    ):
        result = await hass.config_entries.flow.async_init(
            "elecway", context={"source": SOURCE_USER}
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"device": CT_SCAN_OPTION}
        )
        assert result["type"] is FlowResultType.FORM
        assert result["step_id"] == "ct_scan"
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_SUBNET: "10.100.200.0/23"}
        )
        assert result["type"] is FlowResultType.FORM
        assert result["step_id"] == "ct_select"
        assert scan_mock.await_count == 1
        assert len(scan_mock.await_args.args[1]) == 510
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"device": MAC}
        )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["result"].unique_id == f"ct_{MAC}"
    assert result["result"].data[CONF_DEVICE_TYPE] == DEVICE_TYPE_CT
    assert result["result"].data[CONF_HOST] == "192.0.2.30"
    assert result["result"].data[CONF_MAC] == MAC


@pytest.mark.parametrize("subnet", ["not-a-subnet", "10.0.0.0/8", ""])
async def test_ct_scan_invalid_subnet(
    hass: HomeAssistant,
    mock_discover: AsyncMock,
    subnet: str,
) -> None:
    """Reject invalid or overly large scan subnets."""
    result = await hass.config_entries.flow.async_init(
        "elecway", context={"source": SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"device": CT_SCAN_OPTION}
    )
    scan_mock = AsyncMock()
    with patch(
        "custom_components.elecway.config_flow.async_discover_ct", scan_mock
    ):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_SUBNET: subnet}
        )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "ct_scan"
    assert result["errors"] == {"base": "invalid_subnet"}
    scan_mock.assert_not_awaited()


async def test_ct_scan_no_devices(
    hass: HomeAssistant,
    mock_discover: AsyncMock,
) -> None:
    """Report when the scanned subnet has no unconfigured CT meters."""
    result = await hass.config_entries.flow.async_init(
        "elecway", context={"source": SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"device": CT_SCAN_OPTION}
    )
    with patch(
        "custom_components.elecway.config_flow.async_discover_ct",
        AsyncMock(return_value={}),
    ):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_SUBNET: "192.0.2.0/30"}
        )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "ct_scan"
    assert result["errors"] == {"base": "no_devices_found"}

