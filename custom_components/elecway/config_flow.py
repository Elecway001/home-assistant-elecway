"""Configure a discovered Elecway device."""

import asyncio
from typing import Any, override

from aioelecway import ElecwayError, StorageClient
import probatio
import voluptuous as vol

from homeassistant.config_entries import ConfigFlow, ConfigFlowResult
from homeassistant.const import CONF_DEVICE, CONF_HOST, CONF_MODEL, CONF_PORT
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.service_info.zeroconf import ZeroconfServiceInfo

from .const import (
    CONF_IDENTITY_SOURCE,
    PLUG_PLACEHOLDER_MAC,
    CONF_SERIAL,
    CONF_SERVICE_NAME,
    DEVICE_TYPE_PLUG,
    PLUG_MANUAL_OPTION,
    PLUG_SCAN_OPTION,
    CONF_DEVICE_ID,
    CONF_DEVICE_TYPE,
    CONF_FW_ID,
    CONF_MAC,
    CONF_SUBNET,
    CONF_SW_VERSION,
    CT_MANUAL_OPTION,
    CT_SCAN_OPTION,
    DEFAULT_CT_PORT,
    DEVICE_TYPE_CT,
    DOMAIN,
    LOGGER,
)
from .ct_api import ElecwayCtApiError, ElecwayCtClient, ElecwayCtConnectionError, is_ct_model
from .ct_identity import ct_product_serial, ct_title, migrate_legacy_placeholder_ct
from .ct_discovery import async_discover_ct, async_discover_ct_mdns, ct_serial_number, is_ct_service, parse_scan_subnet
from .discovery import async_discover, storage_serial_number
from .plug_api import ElecwayPlugClient, ElecwayPlugError, normalize_plug_mac
from .plug_discovery import async_discover_plugs, async_scan_plugs, plug_serial_number


class ElecwayConfigFlow(ConfigFlow, domain=DOMAIN):
    """Configure one entry per storage serial number or CT meter MAC."""

    VERSION = 1

    def __init__(self) -> None:
        """Initialize discovery state."""
        self._devices: dict[str, ZeroconfServiceInfo] = {}
        self._discovery: ZeroconfServiceInfo
        self._ct_devices: dict[str, dict[str, Any]] = {}
        self._ct_mdns_info: dict[tuple[str, int], tuple[str, str | None]] = {}
        self._ct_pending: dict[str, Any] = {}
        self._plug_devices: dict[str, dict[str, Any]] = {}
        self._plug_pending: dict[str, Any] = {}
        self._plug_scan_devices: dict[str, dict[str, Any]] = {}

    @override
    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Select a discovered storage device or add a CT meter manually."""
        if user_input is not None:
            selected = user_input[CONF_DEVICE]
            if selected == PLUG_SCAN_OPTION:
                return await self.async_step_plug_scan()
            if selected == PLUG_MANUAL_OPTION:
                return await self.async_step_plug()
            if selected in self._plug_devices:
                self._plug_pending = self._async_plug_identity(self._plug_devices[selected])
                return await self.async_step_plug_confirm()
            if selected == CT_MANUAL_OPTION:
                return await self.async_step_ct()
            if selected == CT_SCAN_OPTION:
                return await self.async_step_ct_scan()
            if selected in self._ct_devices:
                self._ct_pending = self._ct_devices[selected]
                return await self.async_step_ct_confirm()
            return await self.async_step_zeroconf(self._devices[selected])

        configured = self._async_current_ids(include_ignore=False)
        results = await asyncio.gather(
            async_discover(self.hass),
            async_discover_ct_mdns(self.hass),
            async_discover_plugs(self.hass),
            return_exceptions=True,
        )
        for source_name, item in zip(("storage", "ct", "plug"), results, strict=True):
            if isinstance(item, asyncio.CancelledError):
                raise item
            if isinstance(item, BaseException):
                LOGGER.warning("mDNS discovery failed for %s: %s", source_name, item)
        storage_devices, ct_devices, plug_devices = (
            {} if isinstance(item, BaseException) else item for item in results
        )
        self._devices = {
            serial: info
            for serial, info in storage_devices.items()
            if serial not in configured
        }
        options = {
            serial: f"{serial} ({info.host})"
            for serial, info in self._devices.items()
        }
        self._ct_mdns_info = {
            (data["host"], data["port"]): (str(data["serial"]), data.get("service_name"))
            for data in ct_devices.values()
            if data.get("serial")
        }
        legacy_ct_endpoints = {
            (entry.data.get(CONF_HOST), entry.data.get(CONF_PORT)): entry
            for entry in self.hass.config_entries.async_entries(DOMAIN)
            if entry.unique_id == f"ct_{PLUG_PLACEHOLDER_MAC}"
        }
        self._ct_devices = {
            key: data
            for key, data in ct_devices.items()
            if f"ct_{key}" not in configured
            and not (
                str(data["info"].get("mac") or "").strip().upper() == PLUG_PLACEHOLDER_MAC
                and (legacy := legacy_ct_endpoints.get((data["host"], data["port"]))) is not None
                and self._legacy_placeholder_matches_serial(
                    legacy, ct_product_serial(data["info"]) or data.get("serial"), data.get("service_name")
                )
            )
        }
        options.update({
            key: f"{ct_title(ct_product_serial(data['info']) or data.get('serial') or key)} ({data['host']})"
            for key, data in self._ct_devices.items()
        })
        self._plug_devices = {}
        for serial, data in plug_devices.items():
            candidate = self._async_plug_identity({**data, "serial": serial,
                                                  CONF_IDENTITY_SOURCE: "mdns"})
            key = f"plug_{candidate['serial']}"
            if key not in configured:
                self._plug_devices[key] = candidate
        options.update({key: f"Elecway Plug {data['serial']} ({data['host']})"
                        for key, data in self._plug_devices.items()})
        options[PLUG_SCAN_OPTION] = "Elecway plug (scan network)"
        options[PLUG_MANUAL_OPTION] = "Elecway plug (manual IP)"
        options[CT_SCAN_OPTION] = "Elecway CT meter (scan network)"
        options[CT_MANUAL_OPTION] = "Elecway CT meter (manual IP)"
        return self.async_show_form(
            step_id="user",
            data_schema=probatio.Schema(
                {probatio.Required(CONF_DEVICE): probatio.In(options)}
            ),
        )

    async def async_step_ct(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Validate and add an Elecway CT meter by IP address."""
        errors: dict[str, str] = {}
        if user_input is not None:
            host = str(user_input[CONF_HOST]).strip()
            port = int(user_input.get(CONF_PORT, DEFAULT_CT_PORT))
            client = ElecwayCtClient(
                async_get_clientsession(self.hass), host, port
            )
            try:
                info = await client.async_get_device_info()
            except ElecwayCtConnectionError:
                errors["base"] = "cannot_connect"
            except ElecwayCtApiError:
                errors["base"] = "invalid_response"
            except Exception:  # noqa: BLE001
                LOGGER.exception("Unexpected error validating Elecway CT meter")
                errors["base"] = "unknown"
            else:
                mac = str(info.get("mac") or "").strip().upper()
                model = str(info.get("model") or "").strip()
                if not mac or not is_ct_model(model):
                    errors["base"] = "invalid_response"
                else:
                    serial, service_name = self._ct_mdns_info.get((host, port), (None, None))
                    if not ct_product_serial(info) and not serial:
                        candidate = await client.async_get_sys_serial()
                        if isinstance(candidate, str):
                            serial = candidate
                    return await self._async_create_ct_entry(
                        mac, info, host, port, serial=serial, service_name=service_name
                    )

        return self.async_show_form(
            step_id="ct",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_HOST): str,
                    vol.Required(CONF_PORT, default=DEFAULT_CT_PORT): vol.All(
                        vol.Coerce(int), vol.Range(min=1, max=65535)
                    ),
                }
            ),
            errors=errors,
        )

    @staticmethod
    def _legacy_placeholder_matches_serial(
        entry: Any, serial: str | None, service_name: str | None = None
    ) -> bool:
        """Only auto-migrate a placeholder-MAC entry when it proves the same SN."""
        if not serial:
            return False
        saved_serial = str(entry.data.get(CONF_SERIAL) or "").strip().upper()
        saved_id_serial = ct_product_serial({"id": entry.data.get(CONF_DEVICE_ID)})
        saved_service = entry.data.get(CONF_SERVICE_NAME)
        return (
            saved_serial == serial.upper()
            or saved_id_serial == serial.upper()
            or (bool(service_name) and saved_service == service_name)
        )

    def _find_legacy_placeholder_ct_entry(
        self, host: str, port: int, serial: str | None, service_name: str | None = None
    ):
        """Find an unmigrated ct_<placeholder_mac> entry proven to be this device."""
        return next(
            (
                entry
                for entry in self.hass.config_entries.async_entries(DOMAIN)
                if entry.unique_id == f"ct_{PLUG_PLACEHOLDER_MAC}"
                and entry.data.get(CONF_HOST) == host
                and entry.data.get(CONF_PORT) == port
                and self._legacy_placeholder_matches_serial(entry, serial, service_name)
            ),
            None,
        )

    async def _async_create_ct_entry(
        self,
        mac: str,
        info: dict[str, Any],
        host: str,
        port: int,
        *,
        serial: str | None = None,
        service_name: str | None = None,
    ) -> ConfigFlowResult:
        """Create a CT meter config entry after identity validation."""
        resolved_serial = ct_product_serial(info) or serial or None
        if mac == PLUG_PLACEHOLDER_MAC:
            if not resolved_serial:
                return self.async_abort(reason="ct_identity_missing")
            if legacy := self._find_legacy_placeholder_ct_entry(
                host, port, resolved_serial, service_name
            ):
                migrate_legacy_placeholder_ct(
                    self.hass, legacy, resolved_serial, service_name=service_name
                )
        unique_suffix = mac if mac != PLUG_PLACEHOLDER_MAC else resolved_serial
        await self.async_set_unique_id(f"ct_{unique_suffix}")
        self._abort_if_unique_id_configured(
            updates={CONF_HOST: host, CONF_PORT: port}
        )
        data: dict[str, Any] = {
            CONF_DEVICE_TYPE: DEVICE_TYPE_CT,
            CONF_SERIAL: resolved_serial,
            CONF_HOST: host,
            CONF_PORT: port,
            CONF_MAC: mac,
            CONF_MODEL: str(info.get("model") or "").strip(),
            CONF_DEVICE_ID: str(info.get("id") or ""),
            CONF_SW_VERSION: str(info.get("ver") or ""),
            CONF_FW_ID: str(info.get("fw_id") or ""),
        }
        if service_name:
            data[CONF_SERVICE_NAME] = service_name
        return self.async_create_entry(
            title=ct_title(resolved_serial or mac),
            data=data,
        )

    async def async_step_ct_scan(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Scan an IPv4 subnet for Elecway CT meters."""
        errors: dict[str, str] = {}
        default_subnet = ""
        if user_input is not None:
            default_subnet = str(user_input.get(CONF_SUBNET, "")).strip()
            try:
                hosts = parse_scan_subnet(default_subnet)
            except ValueError:
                errors["base"] = "invalid_subnet"
            else:
                devices = await async_discover_ct(
                    async_get_clientsession(self.hass), hosts
                )
                configured = self._async_current_ids(include_ignore=False)
                configured_endpoints = {
                    (entry.data.get(CONF_HOST), entry.data.get(CONF_PORT))
                    for entry in self.hass.config_entries.async_entries(DOMAIN)
                    if entry.data.get(CONF_DEVICE_TYPE) == DEVICE_TYPE_CT
                }
                self._ct_devices = {}
                for key, data in devices.items():
                    mdns_serial, mdns_service = self._ct_mdns_info.get(
                        (data["host"], data["port"]), (None, None)
                    )
                    serial = data.get("serial") or mdns_serial
                    mac = str(data["info"].get("mac") or "").strip().upper()
                    unique_suffix = mac if mac != PLUG_PLACEHOLDER_MAC else (serial or mac)
                    if f"ct_{unique_suffix}" in configured:
                        continue
                    if mac == PLUG_PLACEHOLDER_MAC and (data["host"], data["port"]) in configured_endpoints:
                        continue
                    extra = {}
                    if serial:
                        extra["serial"] = serial
                    if mdns_service:
                        extra["service_name"] = mdns_service
                    self._ct_devices[key] = {**data, **extra}
                if not self._ct_devices:
                    errors["base"] = "no_devices_found"
                else:
                    return await self.async_step_ct_select()

        return self.async_show_form(
            step_id="ct_scan",
            data_schema=vol.Schema(
                {vol.Required(CONF_SUBNET, default=default_subnet): str}
            ),
            errors=errors,
        )

    async def async_step_ct_select(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Select a CT meter found by subnet scan."""
        if user_input is not None:
            key = str(user_input[CONF_DEVICE])
            data = self._ct_devices.get(key)
            if data is not None:
                mac = str(data["info"].get("mac") or "").strip().upper()
                mdns_serial, mdns_service = self._ct_mdns_info.get(
                    (data["host"], data["port"]), (None, None)
                )
                serial = data.get("serial") or mdns_serial
                service_name = data.get("service_name") or mdns_service
                return await self._async_create_ct_entry(
                    mac, data["info"], data["host"], data["port"],
                    serial=serial, service_name=service_name,
                )
        options = {
            key: (
                f"{ct_title(ct_product_serial(data['info']) or data.get('serial') or str(data['info'].get('mac') or '').strip().upper() or key)}"
                f" ({data['host']})"
            )
            for key, data in self._ct_devices.items()
        }
        return self.async_show_form(
            step_id="ct_select",
            data_schema=probatio.Schema(
                {probatio.Required(CONF_DEVICE): probatio.In(options)}
            ),
        )

    @override
    async def async_step_zeroconf(
        self, discovery_info: ZeroconfServiceInfo
    ) -> ConfigFlowResult:
        """Handle supported storage and CT announcements."""
        if discovery_info.type == "_http._tcp.local." and (serial := plug_serial_number(discovery_info.name)):
            if discovery_info.port is None:
                return self.async_abort(reason="not_supported")
            try:
                info = await ElecwayPlugClient(async_get_clientsession(self.hass), discovery_info.host, discovery_info.port).async_get_device_info()
            except ElecwayPlugError:
                return self.async_abort(reason="cannot_connect")
            self._plug_pending = self._async_plug_identity({
                "info": info, "host": discovery_info.host, "port": discovery_info.port,
                "serial": serial, "service_name": discovery_info.name, CONF_IDENTITY_SOURCE: "mdns",
            })
            await self.async_set_unique_id(f"plug_{self._plug_pending['serial']}")
            self._abort_if_plug_configured(discovery_info.host, discovery_info.port)
            return await self.async_step_plug_confirm()
        if is_ct_service(discovery_info.name, discovery_info.type):
            port = (
                discovery_info.port
                if discovery_info.type == "_http._tcp.local."
                else DEFAULT_CT_PORT
            )
            if port is None:
                return self.async_abort(reason="not_supported")
            try:
                info = await ElecwayCtClient(
                    async_get_clientsession(self.hass), discovery_info.host, port
                ).async_get_device_info()
            except (ElecwayCtConnectionError, ElecwayCtApiError):
                return self.async_abort(reason="cannot_connect")
            mac = str(info.get("mac") or "").strip().upper()
            if not mac or not is_ct_model(str(info.get("model") or "")):
                return self.async_abort(reason="not_supported")
            serial = ct_product_serial(info) or ct_serial_number(discovery_info.name, discovery_info.type)
            service_name = discovery_info.name if serial else None
            if mac == PLUG_PLACEHOLDER_MAC:
                if not serial:
                    return self.async_abort(reason="ct_identity_missing")
                if legacy := self._find_legacy_placeholder_ct_entry(
                    discovery_info.host, port, serial, service_name
                ):
                    migrate_legacy_placeholder_ct(
                        self.hass, legacy, serial, service_name=service_name
                    )
            unique_suffix = mac if mac != PLUG_PLACEHOLDER_MAC else serial
            await self.async_set_unique_id(f"ct_{unique_suffix}")
            updates: dict[str, Any] = {CONF_HOST: discovery_info.host, CONF_PORT: port}
            if serial:
                updates[CONF_SERIAL] = serial
            if service_name:
                updates[CONF_SERVICE_NAME] = service_name
            self._abort_if_unique_id_configured(updates=updates)
            self._ct_pending = {
                "info": info,
                "host": discovery_info.host,
                "port": port,
                "serial": serial,
                "service_name": service_name,
            }
            return await self.async_step_ct_confirm()
        if not (serial := storage_serial_number(discovery_info.name)):
            return self.async_abort(reason="not_supported")
        if discovery_info.port is None:
            return self.async_abort(reason="not_supported")
        await self.async_set_unique_id(serial)
        self._abort_if_unique_id_configured(
            updates={CONF_HOST: discovery_info.host, CONF_PORT: discovery_info.port}
        )
        self._discovery = discovery_info
        self.context["title_placeholders"] = {"serial_number": serial}
        return await self.async_step_confirm()

    async def async_step_plug_scan(self, user_input=None) -> ConfigFlowResult:
        """Scan a subnet using read-only HTTP, independent of mDNS."""
        errors = {}
        subnet = ""
        if user_input is not None:
            subnet = str(user_input.get(CONF_SUBNET, "")).strip()
            try:
                hosts = parse_scan_subnet(subnet)
            except ValueError:
                errors["base"] = "invalid_subnet"
            else:
                devices = await async_scan_plugs(async_get_clientsession(self.hass), hosts)
                configured_endpoints = {
                    (entry.data.get(CONF_HOST), entry.data.get(CONF_PORT))
                    for entry in self.hass.config_entries.async_entries(DOMAIN)
                    if entry.data.get(CONF_DEVICE_TYPE) == DEVICE_TYPE_PLUG
                }
                self._plug_scan_devices = {
                    host: data for host, data in devices.items()
                    if (data["host"], data["port"]) not in configured_endpoints
                }
                if self._plug_scan_devices:
                    return await self.async_step_plug_select()
                errors["base"] = "no_plugs_found"
        return self.async_show_form(step_id="plug_scan", data_schema=vol.Schema({
            vol.Required(CONF_SUBNET, default=subnet): str,
        }), errors=errors)

    async def async_step_plug_select(self, user_input=None) -> ConfigFlowResult:
        if user_input is not None:
            host = str(user_input[CONF_DEVICE])
            if host in self._plug_scan_devices:
                self._plug_pending = dict(self._plug_scan_devices[host])
                self._plug_pending = self._async_plug_identity(self._plug_pending)
                return await self.async_step_plug_confirm()
        options = {host: f"{data['info']['model']} ({host})"
                   for host, data in self._plug_scan_devices.items()}
        return self.async_show_form(step_id="plug_select", data_schema=probatio.Schema({
            probatio.Required(CONF_DEVICE): probatio.In(options),
        }))

    def _async_plug_identity(self, data):
        """Use available identity without requiring a serial from the user."""
        host, port = data["host"], data["port"]
        mac = normalize_plug_mac(data["info"].get("mac"))
        entries = [entry for entry in self.hass.config_entries.async_entries(DOMAIN)
                   if entry.data.get(CONF_DEVICE_TYPE) == DEVICE_TYPE_PLUG]
        known = next((item for item in self._plug_devices.values()
                      if item["host"] == host and item["port"] == port), None)
        announcement = data if data.get("serial") and data.get("service_name") else known
        announced_serial = announcement.get("serial") if announcement else None
        # A known mDNS serial outranks an address which DHCP may have reassigned.
        match = next((entry for entry in entries
                      if announced_serial and entry.data.get(CONF_SERIAL) == announced_serial
                      and entry.data.get(CONF_IDENTITY_SOURCE, "mdns") == "mdns"), None)
        if match is None and mac and mac != PLUG_PLACEHOLDER_MAC:
            match = next((entry for entry in entries
                          if normalize_plug_mac(entry.data.get(CONF_MAC)) == mac), None)
        if match is None:
            match = next((entry for entry in entries
                          if entry.data.get(CONF_HOST) == host and entry.data.get(CONF_PORT) == port
                          and (not announced_serial
                               or entry.data.get(CONF_IDENTITY_SOURCE, "mdns") != "mdns"
                               or entry.data.get(CONF_SERIAL) == announced_serial)), None)
        if match is not None:
            return {**data, "serial": match.data[CONF_SERIAL],
                    "service_name": match.data.get(CONF_SERVICE_NAME, ""),
                    CONF_IDENTITY_SOURCE: match.data.get(CONF_IDENTITY_SOURCE, "mdns")}
        if announcement is not None:
            return {**data, "serial": announcement["serial"],
                    "service_name": announcement["service_name"], CONF_IDENTITY_SOURCE: "mdns"}
        if mac and mac != PLUG_PLACEHOLDER_MAC:
            identity, source = f"mac_{mac}", "mac"
        else:
            # Keep placeholder-MAC devices separate. This is an endpoint ID,
            # never presented as the product's actual serial number.
            import hashlib
            identity = "address_" + hashlib.sha256(f"{host.lower()}:{port}".encode()).hexdigest()[:24]
            source = "address"
        return {**data, "serial": identity, "service_name": "", CONF_IDENTITY_SOURCE: source}

    def _abort_if_plug_configured(self, host: str, port: int) -> None:
        """Keep generated IP titles in sync while retaining user-chosen names."""
        entry = next((entry for entry in self.hass.config_entries.async_entries(DOMAIN)
                      if entry.unique_id == self.unique_id), None)
        if (entry is not None and host != entry.data.get(CONF_HOST)
            and entry.title == f"Elecway Plug {entry.data.get(CONF_HOST)}"):
            self.hass.config_entries.async_update_entry(entry, title=f"Elecway Plug {host}")
        # Let HA update data and schedule the normal reload for loaded entries.
        self._abort_if_unique_id_configured(updates={CONF_HOST: host, CONF_PORT: port})

    async def async_step_plug(self, user_input=None) -> ConfigFlowResult:
        """Add a plug with just its IP; HTTP port defaults to 80."""
        errors = {}
        if user_input is not None:
            host = str(user_input[CONF_HOST]).strip()
            port = int(user_input.get(CONF_PORT, 80))
            try:
                info = await ElecwayPlugClient(async_get_clientsession(self.hass), host, port).async_get_device_info()
            except ElecwayPlugError:
                errors["base"] = "cannot_connect"
            except Exception:  # noqa: BLE001
                LOGGER.exception("Unexpected error validating Elecway plug")
                errors["base"] = "unknown"
            else:
                self._plug_pending = self._async_plug_identity({"info": info, "host": host, "port": port})
                return await self.async_step_plug_confirm()
        return self.async_show_form(step_id="plug", data_schema=vol.Schema({
            vol.Required(CONF_HOST): str,
            vol.Required(CONF_PORT, default=80): vol.All(vol.Coerce(int), vol.Range(min=1, max=65535)),
        }), errors=errors)

    async def async_step_plug_confirm(self, user_input=None) -> ConfigFlowResult:
        data = self._plug_pending
        serial = data["serial"]
        label = serial if data.get(CONF_IDENTITY_SOURCE, "mdns") == "mdns" else data["host"]
        self.context["title_placeholders"] = {"serial_number": label}
        if user_input is None:
            # Older frontend translation caches still reference {serial}.
            # Supply a display label, never the synthetic endpoint identifier.
            return self.async_show_form(step_id="plug_confirm", description_placeholders={
                "host": data["host"], "serial": label,
            })
        await self.async_set_unique_id(f"plug_{serial}")
        self._abort_if_plug_configured(data["host"], data["port"])
        identity_source = data.get(CONF_IDENTITY_SOURCE, "mdns")
        for entry in self.hass.config_entries.async_entries(DOMAIN):
            if (
                entry.data.get(CONF_DEVICE_TYPE) == DEVICE_TYPE_PLUG
                and entry.data.get(CONF_HOST) == data["host"]
                and entry.data.get(CONF_PORT) == data["port"]
                and (
                    identity_source == "address"
                    or entry.data.get(CONF_IDENTITY_SOURCE, "mdns") == "address"
                )
            ):
                return self.async_abort(reason="already_configured")
        label = serial if data.get(CONF_IDENTITY_SOURCE, "mdns") == "mdns" else data["host"]
        return self.async_create_entry(title=f"Elecway Plug {label}", data={
            CONF_DEVICE_TYPE: DEVICE_TYPE_PLUG, CONF_HOST: data["host"], CONF_PORT: data["port"],
            CONF_SERIAL: serial, CONF_SERVICE_NAME: data["service_name"],
            CONF_IDENTITY_SOURCE: data.get(CONF_IDENTITY_SOURCE, "mdns"), CONF_MAC: normalize_plug_mac(data["info"].get("mac")) or "",
            CONF_MODEL: data["info"]["model"],
        })

    async def async_step_ct_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask before adding a CT found on the local network."""
        data = self._ct_pending
        mac = str(data["info"]["mac"]).strip().upper()
        serial = data.get("serial")
        label = ct_product_serial(data["info"]) or serial or mac
        self.context["title_placeholders"] = {"serial_number": label}
        if user_input is not None:
            return await self._async_create_ct_entry(
                mac,
                data["info"],
                data["host"],
                data["port"],
                serial=serial,
                service_name=data.get("service_name"),
            )
        return self.async_show_form(
            step_id="ct_confirm",
            description_placeholders={"serial": label, "mac": mac, "host": data["host"]},
        )

    async def async_step_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Validate a live report before saving the entry."""
        errors: dict[str, str] = {}
        if user_input is not None:
            assert self._discovery.port is not None
            client = StorageClient(
                async_get_clientsession(self.hass),
                self._discovery.host,
                self._discovery.port,
                self.unique_id,
            )
            try:
                data = await client.connect()
            except ElecwayError:
                errors["base"] = "cannot_connect"
            except Exception:  # noqa: BLE001
                LOGGER.exception("Unexpected error validating Elecway storage")
                errors["base"] = "unknown"
            else:
                self._abort_if_unique_id_configured()
                return self.async_create_entry(
                    title=f"Elecway {data.serial_number}",
                    data={
                        CONF_HOST: self._discovery.host,
                        CONF_PORT: self._discovery.port,
                        CONF_MODEL: data.model,
                    },
                )
            finally:
                await client.disconnect()

        return self.async_show_form(
            step_id="confirm",
            description_placeholders={"serial_number": self.unique_id or ""},
            errors=errors,
        )
