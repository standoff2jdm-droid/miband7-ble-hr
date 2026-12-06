"""Real-time low-latency BLE RSSI monitor using BlueZ DuplicateData streaming."""
from __future__ import annotations

import argparse
import asyncio
import datetime as dt
import json
import os
import signal
import sys
import threading
import time
from collections import deque
from dataclasses import dataclass
from typing import Callable, Optional

from . import miband7_ble


@dataclass
class RssiSample:
    mac: str
    name: str
    rssi: int
    ts: float
    dt_ms: Optional[float] = None
    connected: bool = False


def rssi_quality(rssi: int) -> tuple[str, int]:
    """Map RSSI dBm (-100..-35) to (label, percent 0..100)."""
    pct = int(round(max(0.0, min(100.0, (rssi + 95.0) * (100.0 / 55.0)))))
    if rssi >= -65:
        return "EXCELLENT", pct
    if rssi >= -75:
        return "GOOD", pct
    if rssi >= -83:
        return "FAIR", pct
    return "WEAK", pct


async def _read_connected_rssi_dbus(mac: str) -> Optional[int]:
    """Query cached BlueZ Device1.RSSI property if the device is currently connected."""
    try:
        from dbus_fast import BusType, Message
        from dbus_fast.aio import MessageBus

        bus = await MessageBus(bus_type=BusType.SYSTEM).connect()
        try:
            dev_path = "/org/bluez/hci0/dev_" + mac.upper().replace(":", "_")
            msg = Message(
                destination="org.bluez",
                path=dev_path,
                interface="org.freedesktop.DBus.Properties",
                member="Get",
                signature="ss",
                body=["org.bluez.Device1", "RSSI"],
            )
            reply = await bus.call(msg)
            if reply.message_type.name == "METHOD_RETURN" and reply.body:
                val = reply.body[0]
                return int(getattr(val, "value", val))
        finally:
            bus.disconnect()
    except Exception:
        return None
    return None


async def stream_ble_rssi(
    mac: Optional[str],
    on_sample: Callable[[RssiSample], None],
    stop_event: Optional[threading.Event] = None,
) -> None:
    """Stream raw BLE advertisements with BlueZ DuplicateData=True (~50-150ms latency)."""
    import bleak

    target_mac = mac.strip().upper() if mac else None
    last_ts_by_mac: dict[str, float] = {}

    def detection_cb(dev, adv) -> None:
        addr = dev.address.upper()
        if target_mac and addr != target_mac:
            return
        rssi = getattr(adv, "rssi", None)
        if rssi is None or int(rssi) == 0:
            return
        now = time.monotonic()
        prev = last_ts_by_mac.get(addr)
        last_ts_by_mac[addr] = now
        dt_ms = (now - prev) * 1000.0 if prev is not None else None
        on_sample(
            RssiSample(
                mac=addr,
                name=dev.name or getattr(adv, "local_name", None) or addr,
                rssi=int(rssi),
                ts=now,
                dt_ms=dt_ms,
                connected=False,
            )
        )

    scanner_kwargs: dict[str, object] = {"detection_callback": detection_cb}
    try:
        from bleak.args.bluez import BlueZScannerArgs

        scanner_kwargs["bluez"] = BlueZScannerArgs(
            filters={"DuplicateData": True, "Transport": "le"}
        )
    except Exception:
        pass

    scanner = bleak.BleakScanner(**scanner_kwargs)  # type: ignore[arg-type]
    await scanner.start()
    try:
        last_conn_poll = 0.0
        while not (stop_event is not None and stop_event.is_set()):
            await asyncio.sleep(0.1)
            now = time.monotonic()
            # If monitoring one MAC and no ADV packets arrive (device is currently connected),
            # fall back to polling BlueZ Device1.RSSI property cleanly.
            if target_mac and (now - last_ts_by_mac.get(target_mac, 0.0)) > 1.2 and (now - last_conn_poll) >= 0.5:
                last_conn_poll = now
                conn_rssi = await _read_connected_rssi_dbus(target_mac)
                if conn_rssi is not None:
                    on_sample(
                        RssiSample(
                            mac=target_mac,
                            name=target_mac,
                            rssi=conn_rssi,
                            ts=now,
                            dt_ms=None,
                            connected=True,
                        )
                    )
    finally:
        await scanner.stop()


def _render_bar(rssi: int, width: int = 24) -> str:
    label, pct = rssi_quality(rssi)
    filled = int(round(width * pct / 100.0))
    bar = "█" * filled + "░" * (width - filled)
    color = "\033[92m" if rssi >= -65 else ("\033[93m" if rssi >= -78 else "\033[91m")
    reset = "\033[0m"
    if not sys.stdout.isatty():
        color = reset = ""
    return f"{color}[{bar}] {rssi:>4} dBm ({pct:>3}% {label}){reset}"


def _run_cli(mac: Optional[str], show_all: bool, as_json: bool) -> int:
    stop_ev = threading.Event()
    signal.signal(signal.SIGINT, lambda *_: stop_ev.set())
    signal.signal(signal.SIGTERM, lambda *_: stop_ev.set())

    history: deque[int] = deque(maxlen=60)
    pkt_times: deque[float] = deque(maxlen=40)
    devices: dict[str, RssiSample] = {}

    if not as_json:
        target_lbl = "ALL BLE devices" if show_all else (mac or "auto")
        print(f"[ble-rssi] real-time monitor ({target_lbl}) — Ctrl+C to stop", flush=True)

    def on_sample(s: RssiSample) -> None:
        if as_json:
            print(
                json.dumps(
                    {
                        "mac": s.mac,
                        "name": s.name,
                        "rssi": s.rssi,
                        "dt_ms": round(s.dt_ms, 1) if s.dt_ms is not None else None,
                        "connected": s.connected,
                        "ts": round(time.time(), 3),
                    }
                ),
                flush=True,
            )
            return

        if show_all:
            devices[s.mac] = s
            now = time.monotonic()
            rows = sorted((d for d in devices.values() if (now - d.ts) < 10.0), key=lambda d: d.rssi, reverse=True)
            if sys.stdout.isatty():
                sys.stdout.write("\033[2J\033[H")
                sys.stdout.write(f"Real-time BLE RSSI Radar ({len(rows)} active, Ctrl+C to quit)\n")
                sys.stdout.write("-" * 78 + "\n")
                for d in rows[:15]:
                    dt_s = f"{d.dt_ms:>5.0f}ms" if d.dt_ms is not None else "   conn" if d.connected else "     --"
                    sys.stdout.write(f"{d.mac}  {d.name[:20]:<20}  {_render_bar(d.rssi, 18)}  dt={dt_s}\n")
                sys.stdout.flush()
            else:
                dt_s = f"{s.dt_ms:.0f}ms" if s.dt_ms is not None else "--"
                print(f"{s.mac} ({s.name})  {s.rssi} dBm  dt={dt_s}", flush=True)
            return

        history.append(s.rssi)
        pkt_times.append(s.ts)
        avg = sum(history) / len(history)
        rate = (len(pkt_times) - 1) / max(0.05, pkt_times[-1] - pkt_times[0]) if len(pkt_times) >= 2 else 0.0
        dt_str = f"{s.dt_ms:>4.0f}ms" if s.dt_ms is not None else ("conn" if s.connected else "  --")
        line = (
            f"{_render_bar(s.rssi)}  "
            f"min:{min(history):>4} avg:{avg:>5.1f} max:{max(history):>4}  "
            f"dt:{dt_str}  {rate:>4.1f} pkt/s  ({s.name})"
        )
        if sys.stdout.isatty():
            sys.stdout.write("\r\033[K" + line)
            sys.stdout.flush()
        else:
            ts_str = dt.datetime.now().strftime("%H:%M:%S.%f")[:-3]
            print(f"[{ts_str}] {line}", flush=True)

    try:
        asyncio.run(stream_ble_rssi(None if show_all else mac, on_sample, stop_event=stop_ev))
    except KeyboardInterrupt:
        pass
    if sys.stdout.isatty() and not as_json:
        print()
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        prog="ble-rssi",
        description="Real-time low-latency BLE signal strength (RSSI dBm) monitor",
    )
    ap.add_argument("mac", nargs="?", default="", help="Target Bluetooth MAC (defaults to saved Mi Band 7 or --all)")
    ap.add_argument("--all", action="store_true", help="Show live radar of all nearby BLE devices")
    ap.add_argument("--json", action="store_true", help="Emit newline-delimited JSON samples")
    args = ap.parse_args(argv)

    mac = args.mac.strip().upper() or None
    show_all = args.all
    if not mac and not show_all:
        try:
            saved_mac, _ = miband7_ble.load_miband7_config()
            if saved_mac:
                mac = saved_mac
            else:
                show_all = True
        except Exception:
            show_all = True
    return _run_cli(mac, show_all=show_all, as_json=args.json)


if __name__ == "__main__":
    raise SystemExit(main())
