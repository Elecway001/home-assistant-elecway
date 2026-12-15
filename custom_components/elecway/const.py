"""Constants for Elecway."""

import logging

DOMAIN = "elecway"
LOGGER = logging.getLogger(__package__)
SERVICE_TYPE = "_http._tcp.local."
SERVICE_PREFIX = "EwayEnergyStorage-"

CONF_DEVICE_TYPE = "device_type"
DEVICE_TYPE_STORAGE = "storage"
DEVICE_TYPE_CT = "ct"

CONF_MAC = "mac"
CONF_DEVICE_ID = "device_id"
CONF_SW_VERSION = "sw_version"
CONF_FW_ID = "fw_id"

CT_MANUAL_OPTION = "__elecway_ct_manual__"
CT_SCAN_OPTION = "__elecway_ct_scan__"
CONF_SUBNET = "subnet"
CT_SCAN_TIMEOUT = 0.8
CT_SCAN_CONCURRENCY = 128
CT_SCAN_MAX_HOSTS = 1024
DEFAULT_CT_PORT = 80
DEFAULT_CT_SCAN_INTERVAL = 5
CT_API_TIMEOUT = 5
CT_MODEL_PREFIX = "ELECWAY-3CT"
CT_SINGLE_PHASE_MODEL_PREFIXES = ("ELECWAY-CT", "SPSW-")
CT_MDNS_SERVICE_TYPES = ("_etc._udp.local.", "_http._tcp.local.")
CT_MDNS_NAME_PREFIXES = ("ewayct-", "elecway-ct", "elecway-3ct")
CT_RPC_GET_DEVICE_INFO = "Shelly.GetDeviceInfo"
CT_RPC_GET_STATUS = "Shelly.GetStatus"

DEVICE_TYPE_PLUG = "plug"
PLUG_MANUAL_OPTION = "__elecway_plug_manual__"
CONF_SERIAL = "serial"
CONF_SERVICE_NAME = "service_name"
PLUG_SERVICE_PREFIX = "EwayPlug-"
PLUG_PLACEHOLDER_MAC = "F008D1D8B8B8"

PLUG_SCAN_OPTION = "__elecway_plug_scan__"

CONF_IDENTITY_SOURCE = "identity_source"
