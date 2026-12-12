#!/usr/bin/env python3
"""Show the stuck-LED demo on a stock Dabao's header pins.

Needs Python 3.9 or later and pyserial, like replay.py, whose console code it
uses. For each build in demo/demo.json (stuck, control, patched):

  bio clear -> bio clk <hz> -> bio pin <LED pins> -> upload the .bin
  -> bio pad -> bio reload -> you look at the named header pin

Put an LED with a resistor (330 ohm to 1 kohm) from the named pin to the
ground pin next to it, or a meter. The script asks what you saw and records
your answer next to what the RTL simulation predicts; it never reads the pin
itself. With --hold S it waits S seconds per build and asks nothing (for a
recording). The board is left with `bio clear`, also after an error or Ctrl-C.

Exit status: 0 finished, 1 the console stopped answering, 2 no board or the
port went away, 3 firmware too old, 130 interrupted.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import platform
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import replay  # noqa: E402
from replay import serial  # noqa: E402

SCHEMA = "bio-phantoms.pin-demo.v1"
ANSWERS = {"h": "high", "high": "high", "on": "high", "l": "low", "low": "low", "off": "low",
           "s": None, "skip": None, "": None}


def describe(build: dict) -> str:
    p = build["probe"]
    lit = "lit (pin driven high)" if build["expect"] == "high" else "dark (pin never driven)"
    return (f"[{build['id']}] {build['meaning']}\n"
            f"  Watch {p['name']} = header pin {p['header_pin']} (LED to ground pin {p['ground_pin']}).\n"
            f"  The RTL simulation predicts: LED {lit}.")


def ask(build: dict, hold: float | None) -> str | None:
    if hold is not None:
        time.sleep(hold)
        return None
    while True:
        reply = input(f"  What does {build['probe']['name']} show? [on/off/skip] ").strip().lower()
        if reply in ANSWERS:
            return ANSWERS[reply]
        print("  Please type on, off or skip.")


def show(con, build: dict, code: bytes, clock_hz: int, hold: float | None) -> dict:
    con.expect("bio clear", ("CLEAR",))
    con.expect(f"bio clk {clock_hz}", ("OK",))
    con.expect("bio pin " + " ".join(str(p) for p in build["claim"]), ("OK",))
    info = replay.upload(con, code)
    print(describe(build))
    seen = ask(build, hold)
    res = {"build": build["id"], "probe": build["probe"], "claim": build["claim"],
           "expected": build["expect"], "observed": seen, "quantum_hz": info["quantum_hz"]}
    if seen is not None:
        res["agrees"] = seen == build["expect"]
    return res


def run(args, kit: dict, demo_dir: Path, meta: dict, results: list, transcript: list) -> int:
    exp = json.loads(Path(args.expected).read_text())
    cfg = exp["console"]
    diag, log = replay.find_board(cfg, args.port, boot=not args.no_boot)
    device, version = (diag["port"], diag["version"]) if diag else (None, None)
    meta.update(port=device, firmware=version, probe_class=diag and diag["class"], boot_sent=len(log["boot"]))
    if device is None:
        print("No serial port found. Is the Dabao plugged in with a data cable?")
        meta["status"] = "no-port"
        return replay.EXIT_PORT
    if diag["class"] not in replay.RUNNABLE:
        print(replay.advice(diag))
        meta["status"] = "no-console"
        return replay.EXIT_PORT
    try:
        ser = serial.Serial(device, cfg["baud"], timeout=cfg["read_poll_s"])
    except (serial.SerialException, OSError) as e:
        print(f"Cannot open {device}: {e}")
        meta["status"] = "no-port"
        return replay.EXIT_PORT
    con = replay.Console(ser, cfg, transcript)
    try:
        if replay.firmware_too_old(version, cfg["min_firmware"]):
            raise replay.OldFirmware(version)
        for build in kit["builds"]:
            if args.build and build["id"] not in args.build:
                continue
            code = (demo_dir / build["bin"]).read_bytes()
            if hashlib.sha256(code).hexdigest() != build["sha256"]:
                raise replay.NoReply(f"{build['bin']} does not match demo.json; unpack the kit again")
            results.append(show(con, build, code, kit["clock_hz"], args.hold))
        meta["status"] = "finished"
        return replay.EXIT_MATCH
    except replay.OldFirmware as e:
        print(f"This console is too old ({e}); update to the official dabao-console {cfg['min_firmware']} "
              f"or later ({cfg['firmware_help']}). Nothing was changed on the board.")
        meta["status"] = "old-firmware"
        return replay.EXIT_FIRMWARE
    except replay.PortLost as e:
        print(f"The serial port went away ({e}).")
        meta["status"] = "port-lost"
        return replay.EXIT_PORT
    except replay.NoReply as e:
        print(f"The console stopped answering: {e}")
        meta["status"] = "no-reply"
        return replay.EXIT_DIFFER
    except (KeyboardInterrupt, EOFError):
        print("Interrupted; clearing the board.")
        meta["status"] = "interrupted"
        return replay.EXIT_INTERRUPT
    finally:
        try:
            con.expect("bio clear", ("CLEAR",))
            meta["cleared"] = True
        except (replay.PortLost, replay.NoReply, KeyboardInterrupt):
            meta["cleared"] = False
        ser.close()


def write_results(out_dir: Path, run_id: str, meta: dict, results: list, transcript: list) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    stem = out_dir / f"{meta['started'].replace(':', '').replace('-', '')}-{run_id}-pins"
    stem.with_suffix(".json").write_text(json.dumps(dict(meta, schema=SCHEMA, results=results,
                                                         transcript=transcript), indent=2) + "\n")
    rows = [f"{r['build']:<8} {r['probe']['name']} (pin {r['probe']['header_pin']})  RTL {r['expected']:<4}"
            f"  seen {r['observed'] or '-'}" for r in results]
    head = [f"{k}: {v}" for k, v in meta.items()]
    stem.with_suffix(".txt").write_text("\n".join(head + [""] + rows + ["", "transcript:"] + transcript) + "\n")
    return stem.with_suffix(".txt")


def main(argv: list | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--port", help="serial port (default: the first that answers `ver xous`)")
    ap.add_argument("--no-boot", action="store_true",
                    help="only report a board in its boot loader, do not send it `boot`")
    ap.add_argument("--expected", default=str(HERE / "expected.json"), help="console settings")
    ap.add_argument("--demo", default=str(HERE / "demo" / "demo.json"))
    ap.add_argument("--out", default=str(HERE / "results"), help="results folder")
    ap.add_argument("--id", default="dabao", help="name part of the results files")
    ap.add_argument("--build", action="append", help="show only this build (repeatable)")
    ap.add_argument("--hold", type=float, help="seconds per build; asks nothing")
    args = ap.parse_args(argv)
    raw = Path(args.demo).read_bytes()
    kit = json.loads(raw)
    meta = {"started": replay.now(), "demo_sha256": hashlib.sha256(raw).hexdigest(),
            "host": f"{platform.system()} {platform.machine()}, Python {platform.python_version()}"}
    results, transcript = [], []
    rc = run(args, kit, Path(args.demo).parent, meta, results, transcript)
    meta["finished"], meta["exit"] = replay.now(), rc
    txt = write_results(Path(args.out), args.id, meta, results, transcript)
    print(f"\nResults: {txt}")
    return rc


if __name__ == "__main__":
    sys.exit(main())
