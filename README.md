# miband7-ble-hr

Pure-Python BLE library and lightweight CLI for streaming live heart rate directly from **Xiaomi Mi Band 7 (Zepp OS / Huami 2021 ECDH)** and any **Standard Bluetooth Heart Rate Sensor (`0x180D` / `0x2A37`)** — zero phone app, zero cloud, zero GUI/VR bloat.

Embed live heart rate cleanly into Python apps, games, OBS browser overlays, Home Assistant, VR tools, or shell pipelines.

## Features

- **Mi Band 7 Direct BLE** (Huami 2021 chunked BLE protocol, NIST B-163 `sect163r2` ECDH + AES-128-ECB handshake, `0x001D` real-time heart rate stream, raw PPG Goertzel fallback estimator).
- **Standard BLE HR (`0x180D` / `0x2A37`)** support (Polar, Garmin, Coospo, Wahoo, etc. — no Auth Key required).
- **Clean Python API**: callback-based `MiBand7BLEMonitor` & `GenericBLEHRMonitor`.
- **Universal CLI Output**:
  - Human-readable timestamps (`--format text`)
  - Single-integer lines (`--format raw`) for piping
  - Newline-delimited JSON (`--format json`)
  - Optional CORS-enabled local JSON endpoint (`--http 127.0.0.1:8787` -> `GET /bpm`)

## Installation

```bash
pip install git+https://github.com/standoff2jdm-droid/miband7-ble-hr.git
```

Or from a local clone:

```bash
git clone https://github.com/standoff2jdm-droid/miband7-ble-hr.git
cd miband7-ble-hr
pip install -e .
```

Dependencies: Python `>=3.10`, `bleak`, `cryptography`.

## Quick CLI Usage

### 1. Find your device

*(For Mi Band 7, disconnect your phone's Bluetooth temporarily so the band advertises freely.)*

```bash
miband7-ble-hr --scan
```

### 2. Save Mi Band 7 Auth Key & MAC (optional)

```bash
miband7-ble-hr --save --mac AA:BB:CC:DD:EE:FF --auth-key 0123456789abcdef0123456789abcdef
```

Config is stored at `~/.config/miband7-ble-hr/config.json` with `0600` permissions (also reads `MIBAND7_MAC` / `MIBAND7_AUTH_KEY` env vars).

### 3. Stream live BPM

```bash
# Live terminal stream
miband7-ble-hr --source miband7

# Standard Bluetooth HR strap/watch (0x180D)
miband7-ble-hr --source ble_hr --mac AA:BB:CC:DD:EE:FF

# NDJSON stream for external scripts / tools
miband7-ble-hr --source miband7 --format json

# Optional local HTTP JSON server for OBS / overlays (GET /bpm)
miband7-ble-hr --source miband7 --http 127.0.0.1:8787

# Real-time low-latency BLE signal strength / antenna tuning monitor
ble-rssi               # follows saved Mi Band 7 MAC (~100ms updates)
ble-rssi --all         # live radar of all nearby BLE devices
ble-rssi --json        # NDJSON RSSI stream
```

## Embed in Your Own Python Project

```python
import asyncio
from miband7_ble_hr import MiBand7BLEMonitor, parse_auth_key

async def main() -> None:
    monitor = MiBand7BLEMonitor(
        mac="AA:BB:CC:DD:EE:FF",  # or None for auto-discovery
        auth_key=parse_auth_key("0123456789abcdef0123456789abcdef"),
        on_bpm=lambda bpm: print("Heart rate:", bpm),
    )
    await monitor.run_forever()

asyncio.run(main())
```

For standard `0x180D` straps/watches:

```python
import asyncio
from miband7_ble_hr import GenericBLEHRMonitor

async def main() -> None:
    monitor = GenericBLEHRMonitor(
        mac=None,  # auto-pick first 0x180D HR device
        on_bpm=lambda bpm: print("HR:", bpm),
    )
    await monitor.run_forever()

asyncio.run(main())
```

## License

MIT
