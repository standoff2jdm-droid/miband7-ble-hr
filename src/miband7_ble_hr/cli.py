#!/usr/bin/env python3
"""Minimal CLI for direct BLE heart-rate streaming (Mi Band 7 & Standard 0x180D) to stdout/JSON/HTTP."""
from __future__ import annotations

import argparse
import asyncio
import datetime as dt
import json
import signal
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Optional

from . import miband7_ble


class _ReuseHTTPServer(HTTPServer):
    allow_reuse_address = True


def format_sample(bpm: int, source: str, connected: bool, fmt: str, ts: Optional[float] = None) -> str:
    """Format one heart-rate sample as plain text, raw BPM integer, or JSON line."""
    now = ts if ts is not None else time.time()
    if fmt == "raw":
        return str(bpm if connected else 0)
    if fmt == "json":
        return json.dumps({"bpm": bpm if connected else 0, "connected": connected, "source": source, "ts": round(now, 3)})
    stamp = dt.datetime.fromtimestamp(now).strftime("%H:%M:%S")
    return f"[{stamp}] {bpm} BPM" if connected and bpm > 0 else f"[{stamp}] -- BPM (disconnected)"


def _start_http_server(bind: str, port: int, state: dict[str, object], source: str, timeout_sec: float) -> _ReuseHTTPServer:
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            if self.path not in ("/", "/bpm", "/health"):
                self.send_response(404)
                self.end_headers()
                return
            ts = float(state["ts"])
            raw_bpm = int(state["bpm"])
            age = max(0.0, time.time() - ts) if ts > 0 else None
            connected = ts > 0 and age is not None and age < timeout_sec and raw_bpm > 0
            payload = {
                "bpm": raw_bpm if connected else 0,
                "connected": connected,
                "source": source,
                "age_sec": round(age, 2) if age is not None else None,
            }
            body = json.dumps(payload).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args: object) -> None:
            pass

    srv = _ReuseHTTPServer((bind, port), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True, name="miband7-http").start()
    print(f"[http] serving GET http://{bind}:{port}/bpm", flush=True)
    return srv


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        prog="miband7-ble-hr",
        description="Direct BLE heart-rate monitor for Xiaomi Mi Band 7 (Huami 2021 ECDH) & 0x180D sensors",
    )
    ap.add_argument("--source", choices=["miband7", "ble_hr"], default="miband7", help="BLE protocol mode")
    ap.add_argument("--mac", default="", help="Bluetooth MAC address (auto-scan if omitted)")
    ap.add_argument("--auth-key", default="", help="32-char hex Huami Auth Key (for Mi Band 7)")
    ap.add_argument("--scan", action="store_true", help="Scan nearby BLE HR / Mi Band 7 devices and exit")
    ap.add_argument("--save", action="store_true", help="Save --mac and --auth-key to config.json and exit")
    ap.add_argument("--test", action="store_true", help="Read one live BPM sample cleanly and exit")
    ap.add_argument("--format", choices=["text", "raw", "json"], default="text", help="Stdout output format")
    ap.add_argument("--http", default="", metavar="HOST:PORT", help="Optional HTTP JSON endpoint (e.g. 127.0.0.1:8787)")
    ap.add_argument("--timeout", type=float, default=15.0, help="Seconds without BLE data before connected=false")
    ap.add_argument("--debug", action="store_true", help="Verbose BLE frame logging")
    args = ap.parse_args(argv)

    if args.scan:
        for kind, rssi, addr, name, uuids in asyncio.run(miband7_ble.scan_ble_hr_devices()):
            print(f"[{kind:7}] {addr}  RSSI={rssi:>4}  {name}  uuids={uuids}")
        return 0

    if args.save:
        if not args.auth_key:
            ap.error("--save requires --auth-key <32-hex-chars>")
        path = miband7_ble.save_miband7_config(args.auth_key, args.mac or None)
        print(f"Saved Mi Band 7 config -> {path}")
        return 0

    if args.test:
        mac = args.mac.strip().upper()
        key_hex = args.auth_key.strip()
        if args.source == "miband7" and (not key_hex or not mac):
            cfg_mac, cfg_key = miband7_ble.load_miband7_config(mac or None, key_hex or None)
            mac = cfg_mac or ""
            key_hex = cfg_key.hex()
        ok, msg = asyncio.run(
            miband7_ble.test_hr_sensor_once(args.source, mac=mac, auth_key_hex=key_hex, timeout_sec=25.0)
        )
        print(msg)
        return 0 if ok else 1

    stop_ev = threading.Event()
    signal.signal(signal.SIGINT, lambda *_: stop_ev.set())
    signal.signal(signal.SIGTERM, lambda *_: stop_ev.set())

    state: dict[str, object] = {"bpm": 0, "ts": 0.0}
    last_printed_ts = 0.0

    def on_bpm(bpm: int) -> None:
        state["bpm"] = bpm
        state["ts"] = time.time()

    http_srv: Optional[_ReuseHTTPServer] = None
    if args.http.strip():
        bind, port_s = args.http.strip().rsplit(":", 1)
        http_srv = _start_http_server(bind, int(port_s), state, args.source, max(3.0, args.timeout))

    if args.source == "miband7":
        mac, key = miband7_ble.load_miband7_config(args.mac or None, args.auth_key or None)
        mon = miband7_ble.MiBand7BLEMonitor(
            mac,
            key,
            on_bpm,
            debug=args.debug,
            log_fn=(lambda m: print(m, flush=True)) if args.format == "text" else (lambda _m: None),
            stop_event=stop_ev,
        )
        threading.Thread(target=lambda: asyncio.run(mon.run_forever()), daemon=True, name="miband7-ble").start()
    else:
        mon_ble = miband7_ble.GenericBLEHRMonitor(
            args.mac.strip().upper() or None,
            on_bpm,
            log_fn=(lambda m: print(m, flush=True)) if args.format == "text" else (lambda _m: None),
            stop_event=stop_ev,
        )
        threading.Thread(target=lambda: asyncio.run(mon_ble.run_forever()), daemon=True, name="ble-hr").start()

    try:
        was_connected = False
        while not stop_ev.is_set():
            ts = float(state["ts"])
            bpm = int(state["bpm"])
            connected = ts > 0 and (time.time() - ts) < max(3.0, args.timeout) and bpm > 0
            if ts > last_printed_ts:
                last_printed_ts = ts
                was_connected = connected
                print(format_sample(bpm, args.source, connected, args.format, ts), flush=True)
            elif was_connected and not connected:
                was_connected = False
                print(format_sample(0, args.source, False, args.format), flush=True)
            stop_ev.wait(0.25)
    finally:
        if http_srv is not None:
            http_srv.shutdown()
            http_srv.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
