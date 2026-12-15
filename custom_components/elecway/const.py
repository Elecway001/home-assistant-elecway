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
DEFAULT_CT_PORT = 80
DEFAULT_CT_SCAN_INTERVAL = 5
CT_API_TIMEOUT = 5
CT_MODEL_PREFIX = "ELECWAY-3CT"
CT_RPC_GET_DEVICE_INFO = "Shelly.GetDeviceInfo"
CT_RPC_GET_STATUS = "Shelly.GetStatus"
