"""Pure-Python BLE Heart Rate library for Xiaomi Mi Band 7 (Huami 2021 ECDH) and Standard 0x180D sensors."""
from __future__ import annotations

from .miband7_ble import (
    GenericBLEHRMonitor,
    Huami2021Decoder,
    Huami2021Encoder,
    MiBand7BLEMonitor,
    PPGHeartRateEstimator,
    ecdh_generate_keypair,
    ecdh_shared_secret,
    load_miband7_config,
    parse_auth_key,
    parse_hr_measurement,
    parse_services_list,
    save_miband7_config,
    scan_ble_hr_devices,
    test_hr_sensor_once,
)
from .rssi import RssiSample, rssi_quality, stream_ble_rssi

__version__ = "0.1.0"

__all__ = [
    "__version__",
    "GenericBLEHRMonitor",
    "Huami2021Decoder",
    "Huami2021Encoder",
    "MiBand7BLEMonitor",
    "PPGHeartRateEstimator",
    "RssiSample",
    "ecdh_generate_keypair",
    "ecdh_shared_secret",
    "load_miband7_config",
    "parse_auth_key",
    "parse_hr_measurement",
    "parse_services_list",
    "rssi_quality",
    "save_miband7_config",
    "scan_ble_hr_devices",
    "stream_ble_rssi",
    "test_hr_sensor_once",
]
