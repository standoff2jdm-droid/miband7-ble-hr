"""Unit tests for pure miband7-ble-hr BLE protocol helpers, PPG estimator, config, and CLI formatting."""
from __future__ import annotations

import json
import math
import struct

from miband7_ble_hr import (
    Huami2021Decoder,
    Huami2021Encoder,
    PPGHeartRateEstimator,
    ecdh_generate_keypair,
    ecdh_shared_secret,
    load_miband7_config,
    parse_auth_key,
    parse_hr_measurement,
    parse_services_list,
    rssi_quality,
    save_miband7_config,
)
from miband7_ble_hr import miband7_ble
from miband7_ble_hr.cli import format_sample


def test_huami_ecdh_chunked_crypto_and_parsers():
    priv_a, pub_a = ecdh_generate_keypair()
    priv_b, pub_b = ecdh_generate_keypair()
    assert ecdh_shared_secret(priv_a, pub_b)[:24] == ecdh_shared_secret(priv_b, pub_a)[:24]

    session_key = bytes(range(16))
    enc = Huami2021Encoder(mtu=23)
    dec = Huami2021Decoder()
    enc.set_encryption(1, session_key)
    dec.set_session_key(session_key)

    chunks = enc.encode_chunks(0x001D, b"\x04\x01\xde\xad\xbe\xef", encrypt=True)
    res = None
    for ch in chunks:
        res = dec.feed(ch)
    assert res == (True, (0x001D, b"\x04\x01\xde\xad\xbe\xef"))

    assert parse_hr_measurement(bytearray([0x00, 74])) == 74
    assert parse_hr_measurement(bytearray([0x01, 0x82, 0x00])) == 130
    assert parse_services_list(bytes([0x04, 0x01, 0x00, 0x1D, 0x00, 0x01])) == {0x001D: True}
    assert len(parse_auth_key("0x00112233445566778899aabbccddeeff")) == 16


def test_ppg_estimator():
    est = PPGHeartRateEstimator()
    for i in range(250):
        t = i / 25.0
        val = int(50000 + 800 * math.sin(2.0 * math.pi * (75.0 / 60.0) * t))
        est.feed_packet(b"\x01\x00" + struct.pack("<i", val))
    bpm = est.estimate(now=10.0)
    assert bpm is not None and 70 <= bpm <= 80


def test_config_roundtrip_and_cli_formatters(monkeypatch, tmp_path):
    cfg_dir = tmp_path / "miband7-ble-hr"
    cfg_file = cfg_dir / "config.json"
    monkeypatch.setattr(miband7_ble, "CONFIG_DIR", cfg_dir)
    monkeypatch.setattr(miband7_ble, "CONFIG_FILE", cfg_file)
    monkeypatch.setattr(miband7_ble, "LEGACY_MIBAND7_FILE", tmp_path / "none.json")

    save_miband7_config("0123456789abcdef0123456789abcdef", "AA:BB:CC:DD:EE:FF")
    mac, key = load_miband7_config()
    assert mac == "AA:BB:CC:DD:EE:FF"
    assert key == bytes.fromhex("0123456789abcdef0123456789abcdef")

    assert format_sample(76, "miband7", True, "raw", ts=1000.0) == "76"
    assert format_sample(76, "miband7", False, "raw", ts=1000.0) == "0"
    parsed = json.loads(format_sample(76, "ble_hr", True, "json", ts=1000.0))
    assert parsed == {"bpm": 76, "connected": True, "source": "ble_hr", "ts": 1000.0}
    assert "76 BPM" in format_sample(76, "miband7", True, "text", ts=1000.0)

    assert rssi_quality(-55) == ("EXCELLENT", 73)
    assert rssi_quality(-70) == ("GOOD", 45)
    assert rssi_quality(-80) == ("FAIR", 27)
    assert rssi_quality(-92)[0] == "WEAK"
