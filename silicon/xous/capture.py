#!/usr/bin/env python3
"""Save the result file the bio-phantoms Xous app prints on the Dabao's USB serial console.

The app (silicon/xous/board, see FLASH.md) runs the plan after boot and then prints
its result file between two marker lines, again every `print_every_s` seconds of
the plan. This script reads the console until it has one whole copy, checks that
it is JSON with the board result schema, and writes it to results/ next to
replay.py (the folder tools/absorb_board.py reads).

Needs Python 3.9 or later and pyserial, nothing else.

  python3 xous/capture.py --port COM5        Windows
  python3 xous/capture.py --port /dev/ttyACM0
  python3 xous/capture.py                    the first serial port that prints the markers

Exit status: 0 saved and every reading matches the RTL; 1 saved and at least one
reading differs (a finding); 2 no port or no result within --wait seconds.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

BEGIN = "----- BEGIN bio-phantoms result -----"
END = "----- END bio-phantoms result -----"
SCHEMA = "bio-phantoms.board-result.v1"
HERE = Path(__file__).resolve().parent


def extract(lines) -> dict | None:
    """The first whole result between the markers in `lines`, parsed; None if there is none yet."""
    body = None
    for raw in lines:
        line = raw.rstrip("\r\n")
        # The log server may put a prefix before the text; the markers are matched anywhere.
        if BEGIN in line:
            body = []
        elif END in line and body is not None:
            try:
                doc = json.loads("\n".join(body))
            except json.JSONDecodeError:
                body = None  # a copy cut short (board reset mid-print): wait for the next one
                continue
            if isinstance(doc, dict) and doc.get("schema") == SCHEMA:
                return doc
            body = None
        elif body is not None:
            body.append(line)
    return None


def out_name(doc: dict, now: float) -> str:
    stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime(now))
    return f"{stamp}-xous.json"


def read_port(device: str, wait_s: float) -> dict | None:
    import serial  # imported here so extract() is usable without pyserial

    lines: list[str] = []
    deadline = time.monotonic() + wait_s
    with serial.Serial(device, 115200, timeout=0.5) as ser:
        pending = b""
        while time.monotonic() < deadline:
            pending += ser.read(4096)
            *done, pending = pending.split(b"\n")
            if done:
                lines += [d.decode("utf-8", "replace") for d in done]
                doc = extract(lines)
                if doc is not None:
                    return doc
    return None


def ports() -> list[str]:
    from serial.tools import list_ports

    return [p.device for p in sorted(list_ports.comports(), key=lambda p: p.device)]


def main(argv: list | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--port", help="serial port (default: try each port in turn)")
    ap.add_argument("--wait", type=float, default=120.0, help="seconds to wait on each port")
    ap.add_argument("--out", default=str(HERE.parent / "results"), help="results folder")
    args = ap.parse_args(argv)
    try:
        import serial  # noqa: F401
    except ImportError:
        print("pyserial is required: python -m pip install --user pyserial", file=sys.stderr)
        return 2
    candidates = [args.port] if args.port else ports()
    if not candidates:
        print("No serial port found. Is the Dabao plugged in and running the app?", file=sys.stderr)
        return 2
    for device in candidates:
        print(f"Reading {device} for up to {args.wait:.0f} s ...")
        try:
            doc = read_port(device, args.wait)
        except OSError as e:
            print(f"  {device}: {e}")
            continue
        if doc is None:
            continue
        out = Path(args.out)
        out.mkdir(parents=True, exist_ok=True)
        path = out / out_name(doc, time.time())
        path.write_text(json.dumps(doc, indent=2) + "\n")
        print(f"Score: {doc.get('score')}")
        if doc.get("app", {}).get("events_summary"):
            print(f"Event register: {doc['app']['events_summary']}")
        print(f"Saved: {path}")
        return 0 if doc.get("exit") == 0 else 1
    print("No result seen. The app prints it again and again once its run is over: check that the"
          " board runs the image (FLASH.md) and try a longer --wait.", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
