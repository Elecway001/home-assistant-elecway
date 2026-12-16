"""Verify serial display migration preserves registry identity and history keys."""
import pytest
from homeassistant.helpers import entity_registry as er
from .test_ct import ct_client, ct_entry, INFO, MAC


@pytest.mark.parametrize("custom_title",[None,"Living room CT"])
async def test_existing_ct_displays_original_sn_without_new_entities(hass,ct_client,ct_entry,device_registry,entity_registry,custom_title):
    ct_entry.add_to_hass(hass)
    if custom_title:
        hass.config_entries.async_update_entry(ct_entry,title=custom_title)
    assert await hass.config_entries.async_setup(ct_entry.entry_id)
    await hass.async_block_till_done()
    old_entities=er.async_entries_for_config_entry(entity_registry,ct_entry.entry_id)
    old_ids={entity.entity_id for entity in old_entities}
    old_device=device_registry.async_get_device_by_identifier(("elecway",f"ct_{MAC}"),ct_entry.entry_id)
    assert await hass.config_entries.async_unload(ct_entry.entry_id)
    ct_client.async_get_device_info.return_value={**INFO,
        "id":"shellypro4pm-CT25101800061","auth_domain":"CT25101800061"}
    assert await hass.config_entries.async_setup(ct_entry.entry_id)
    await hass.async_block_till_done()
    assert ct_entry.unique_id==f"ct_{MAC}"
    assert ct_entry.data["serial"]=="CT25101800061"
    assert ct_entry.title==(custom_title or "Elecway CT 25101800061")
    device=device_registry.async_get_device_by_identifier(("elecway",f"ct_{MAC}"),ct_entry.entry_id)
    assert device.serial_number=="CT25101800061"
    assert device.id==old_device.id
    assert ("mac", "aa:bb:cc:dd:ee:ff") in device.connections
    entries=er.async_entries_for_config_entry(entity_registry,ct_entry.entry_id)
    assert len(entries)==76
    assert {entity.entity_id for entity in entries}==old_ids
    assert all(e.unique_id.startswith(f"ct_{MAC.lower()}_") for e in entries)


async def test_unreported_product_sn_is_not_replaced_with_mac(hass,ct_client,ct_entry,device_registry):
    ct_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(ct_entry.entry_id)
    await hass.async_block_till_done()
    device=device_registry.async_get_device_by_identifier(("elecway",f"ct_{MAC}"),ct_entry.entry_id)
    assert device.serial_number is None


async def test_device_registry_updates_when_sn_arrives_on_subsequent_refresh(
    hass, ct_client, ct_entry, device_registry
):
    ct_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(ct_entry.entry_id)
    await hass.async_block_till_done()
    device = device_registry.async_get_device_by_identifier(("elecway", f"ct_{MAC}"), ct_entry.entry_id)
    assert device.serial_number is None
    ct_client.async_get_device_info.return_value = {
        **INFO, "id": "shellypro4pm-CT25101800061", "auth_domain": "CT25101800061",
    }
    await ct_entry.runtime_data.async_refresh()
    await hass.async_block_till_done()
    updated = device_registry.async_get(device.id)
    assert updated.serial_number == "CT25101800061"
    assert updated.name == "Elecway CT 25101800061"


async def test_ct_confirmation_supports_old_and_new_cached_text(hass,mock_setup_entry,mock_discover,ct_client):
    from homeassistant.config_entries import SOURCE_USER
    import json
    from pathlib import Path
    ct_client.async_get_device_info.return_value={**INFO,"auth_domain":"CT25101800061"}
    # Use the mDNS picker to exercise the CT confirmation path without adding.
    from unittest.mock import patch
    found={MAC:{"info":ct_client.async_get_device_info.return_value,"host":"192.0.2.30","port":80}}
    with patch("custom_components.elecway.config_flow.async_discover_ct_mdns",return_value=found):
        result=await hass.config_entries.flow.async_init("elecway",context={"source":SOURCE_USER})
    result=await hass.config_entries.flow.async_configure(result["flow_id"],{"device":MAC})
    values=result["description_placeholders"]
    current=json.loads((Path(__file__).parents[1]/"custom_components/elecway/translations/en.json").read_text())["config"]["step"]["ct_confirm"]["description"]
    assert "CT25101800061" in current.format(**values)
    assert MAC in "Set up Elecway CT {mac} at {host}?".format(**values)
