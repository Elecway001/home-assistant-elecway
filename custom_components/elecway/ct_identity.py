"""Extract product serials without confusing them with network identities."""
from collections.abc import Mapping
import re
from typing import Any


def ct_product_serial(info: Mapping[str, Any]) -> str | None:
    """C3 firmware returns the SN in auth_domain and shellypro4pm-<SN>.

    Ignore MAC-only IDs from other Shelly-compatible firmware. Identity and
    entity unique IDs remain MAC-based; this value is display metadata only.
    """
    candidates = [info.get(key) for key in ("serial", "serial_number", "sn", "device_sn", "auth_domain")]
    device_id = str(info.get("id") or "").strip()
    if device_id.lower().startswith("shellypro4pm-"):
        candidates.append(device_id[len("shellypro4pm-"):])
    for value in candidates:
        serial = str(value or "").strip().upper()
        if re.fullmatch(r"CT[A-Z0-9_-]{1,62}", serial):
            return serial
    return None


def ct_title(label: str) -> str:
    """Format a CT display title without duplicating the CT/Elecway prefix."""
    text = label.strip()
    upper = text.upper()
    if upper.startswith("ELECWAY-"):
        return text
    if upper.startswith("CT") and len(text) > 2:
        suffix = text[2:].lstrip("-_")
        if suffix:
            return f"Elecway CT {suffix}"
    return f"Elecway CT {text}"


def migrate_legacy_placeholder_ct(
    hass: Any,
    entry: Any,
    serial: str,
    *,
    service_name: str | None = None,
) -> None:
    """Upgrade a legacy ct_<placeholder_mac> entry to ct_<serial> in-place."""
    from homeassistant.config_entries import ConfigEntryState
    from homeassistant.helpers import device_registry as dr, entity_registry as er
    from .const import CONF_SERIAL, CONF_SERVICE_NAME, DOMAIN, PLUG_PLACEHOLDER_MAC

    old_uid = f"ct_{PLUG_PLACEHOLDER_MAC}"
    new_uid = f"ct_{serial}"
    if entry.unique_id != old_uid or not serial:
        return

    new_title = ct_title(serial)
    device_registry = dr.async_get(hass)
    if device := device_registry.async_get_device(identifiers={(DOMAIN, old_uid)}):
        kwargs: dict[str, Any] = {
            "new_identifiers": {(DOMAIN, new_uid)},
            "serial_number": serial,
        }
        if device.name == f"Elecway CT {PLUG_PLACEHOLDER_MAC}":
            kwargs["name"] = new_title
        device_registry.async_update_device(device.id, **kwargs)

    entity_registry = er.async_get(hass)
    old_prefix = f"{old_uid.lower()}_"
    new_prefix = f"{new_uid.lower()}_"
    for entity in er.async_entries_for_config_entry(entity_registry, entry.entry_id):
        if entity.unique_id.startswith(old_prefix):
            entity_registry.async_update_entity(
                entity.entity_id,
                new_unique_id=new_prefix + entity.unique_id[len(old_prefix) :],
            )

    new_data = {**entry.data, CONF_SERIAL: serial}
    if service_name:
        new_data[CONF_SERVICE_NAME] = service_name
    title = new_title if entry.title == f"Elecway CT {PLUG_PLACEHOLDER_MAC}" else entry.title
    hass.config_entries.async_update_entry(
        entry, unique_id=new_uid, data=new_data, title=title
    )
    if entry.state is ConfigEntryState.LOADED:
        hass.config_entries.async_schedule_reload(entry.entry_id)
