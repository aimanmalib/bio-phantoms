#!/usr/bin/env python3
"""Replay the phantom-register tests on a stock Dabao through dabao-console.

Needs Python 3.9 or later and pyserial, nothing else. No firmware is built or
flashed: only the console's own `bio` commands are used (dabao-console v0.10.2
or later). For every test in expected.json and every `bio clk` value:

  bio clear -> bio clk <hz> -> upload the .bin -> bio pad -> bio reload
  -> the test's rx/tx steps -> compare the FIFO0 words with the RTL -> bio clear

The board is always left with `bio clear`, also after an error or Ctrl-C.
Results go to results/<UTC time>-<id>.json and .txt next to this file; the
.json follows result.schema.json and every reading carries its host time in ms.

The upload chunk format (2-byte index, 64 data bytes, CRC-32, base64) is the
one of baochip bio-loader (bio_loader.py, Apache-2.0).

Exit status: 0 every reading matches the RTL; 1 the run finished and at least
one reading differs or could not be read (a finding, see the .txt); 2 no Dabao
found or the port went away; 3 the firmware is older than the console's
min_firmware in expected.json or has no `bio rx`; 130 interrupted.

  python3 replay.py                      find the board and run every test
  python3 replay.py --port COM5          use this port
  python3 replay.py --test t1-bug2 --clock odd
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import platform
import re
import struct
import sys
import time
import zlib
from datetime import datetime, timezone
from pathlib import Path

try:
    import serial
    from serial.tools import list_ports
except ImportError:  # pragma: no cover - message for a machine without pyserial
    sys.exit("pyserial is required: python -m pip install --user pyserial")

HERE = Path(__file__).resolve().parent
SCHEMA = "bio-phantoms.board-result.v1"
EXIT_MATCH, EXIT_DIFFER, EXIT_PORT, EXIT_FIRMWARE, EXIT_INTERRUPT = 0, 1, 2, 3, 130
LOG_RE = re.compile(r"^(?:INFO|WARN|ERR |DBG |TRCE):(\S+): (.*) \((\S+)\)$")
WORD_RE = re.compile(r"^[0-9a-f]{1,8}$")
QUANTUM_RE = re.compile(r"Actual quantum frequency: (\d+)\s*Hz")
CORE_RE = re.compile(r"Set core to run .*?Core(\d+)")
VERSION_PREFIX = "Xous version"
VERSION_RE = re.compile(r"v(\d+)\.(\d+)\.(\d+)")
TIMEOUT_WORD = "timeout"
ERR_REPLY = "ERR"
NO_COMMAND_REPLY = "Commands:"
ECHO_PREFIX = "[console]"


class PortLost(Exception):
    """The serial port stopped working."""


class NoReply(Exception):
    """No recognised reply within the timeout."""


class OldFirmware(Exception):
    """The console has no `bio rx`."""


class Console:
    """Line protocol of dabao-console; every line in and out goes to `transcript`."""

    def __init__(self, ser, cfg: dict, transcript: list):
        self.ser, self.cfg, self.transcript = ser, cfg, transcript
        self.buf = b""

    def _line(self, deadline: float):
        while b"\n" not in self.buf:
            if time.monotonic() > deadline:
                return None
            try:
                self.buf += self.ser.read(self.ser.in_waiting or 1)
            except (serial.SerialException, OSError) as e:
                raise PortLost(str(e)) from e
        raw, self.buf = self.buf.split(b"\n", 1)
        text = raw.decode("ascii", errors="replace").strip()
        self.transcript.append("< " + text)
        return text

    def command(self, line: str, ok: tuple, timeout: float | None = None) -> tuple:
        """Send one line, return (reply, other lines) once a line in `ok` (or
        "<ok>: ..."), "ERR..." or "Commands: ..." arrives. Raises NoReply after `timeout`."""
        self.transcript.append("> " + line)
        try:
            self.ser.write((line + "\n").encode("ascii"))
        except (serial.SerialException, OSError) as e:
            raise PortLost(str(e)) from e
        deadline = time.monotonic() + (timeout or self.cfg["reply_timeout_s"])
        lines = []
        while True:
            text = self._line(deadline)
            if text is None:
                raise NoReply(line)
            if not text or text.startswith(ECHO_PREFIX) or text == line:
                continue
            if text in ok or text.split(":")[0] in ok or text.startswith((ERR_REPLY, NO_COMMAND_REPLY)):
                return text, lines
            lines.append(text)

    def expect(self, line: str, ok: tuple, timeout: float | None = None) -> list:
        """`command` with retries; returns the other lines of the accepted reply."""
        for attempt in range(self.cfg["max_retries"] + 1):
            try:
                reply, lines = self.command(line, ok, timeout)
            except NoReply:
                reply, lines = None, []
            if reply in ok:
                return lines
        raise NoReply(f"{line!r}: no {'/'.join(ok)} after {attempt + 1} tries")


def log_args(lines: list) -> list:
    """The message part of each console log line ("INFO:module: msg (file:line)")."""
    out = []
    for text in lines:
        m = LOG_RE.match(text)
        if m:
            out.append(m.group(2))
    return out


def parse_rx(lines: list) -> tuple:
    """Words read by `bio rx` and the number of reads. The console logs each
    read as a bare hex word; a read that waited too long is logged as "timeout"
    followed by the (empty) register value, which is not a FIFO0 word."""
    words, reads, timed_out = [], 0, False
    for msg in log_args(lines):
        if msg == TIMEOUT_WORD:
            timed_out = True
        elif WORD_RE.match(msg):
            reads += 1
            if not timed_out:
                words.append(f"0x{int(msg, 16):08X}")
            timed_out = False
    return words, reads


def make_chunk(index: int, data: bytes, cfg: dict) -> bytes:
    """2-byte big-endian index, data, CRC-32 (big-endian) over both."""
    head = index.to_bytes(cfg["chunk_index_bytes"], "big") + data
    return head + struct.pack(">I", zlib.crc32(head) & 0xFFFFFFFF)


def upload(con: Console, code: bytes) -> dict:
    """Upload one program and start it; returns what the console logged."""
    size = con.cfg["chunk_data_bytes"]
    code += bytes(-len(code) % size)
    done = False
    for i in range(0, len(code), size):
        wire = base64.b64encode(make_chunk(i // size, code[i:i + size], con.cfg)).decode("ascii")
        reply = None
        for _ in range(con.cfg["max_retries"] + 1):
            try:
                reply, _lines = con.command("bio " + wire, ("OK", "SUCCESS"))
            except NoReply:
                reply = None
            if reply in ("OK", "SUCCESS"):
                break
        if reply not in ("OK", "SUCCESS"):
            raise NoReply(f"chunk {i // size}: {reply!r}")
        done = reply == "SUCCESS"
        time.sleep(con.cfg["line_delay_s"])
    if not done:
        con.expect("bio pad", ("SUCCESS",))
    lines = con.expect("bio reload", ("BIO load successful",))
    info = {"quantum_hz": None, "core": None}
    for msg in log_args(lines):
        q, c = QUANTUM_RE.search(msg), CORE_RE.search(msg)
        if q:
            info["quantum_hz"] = int(q.group(1))
        if c:
            info["core"] = int(c.group(1))
    return info


def probe(device: str, cfg: dict):
    """Firmware version string when `device` answers `ver xous`, else None."""
    try:
        ser = serial.Serial(device, cfg["baud"], timeout=0.1, write_timeout=cfg["probe_timeout_s"])
    except (serial.SerialException, OSError):
        return None
    try:
        con = Console(ser, cfg, [])
        ser.reset_input_buffer()
        reply, _ = con.command("ver xous", (VERSION_PREFIX,), cfg["probe_timeout_s"])
    except (NoReply, PortLost, serial.SerialException, ValueError):
        return None
    finally:
        ser.close()
    return reply if reply.startswith(VERSION_PREFIX) else None


def find_port(cfg: dict, explicit: str | None):
    """(device, version); version is None when the board did not answer."""
    if explicit:
        return explicit, probe(explicit, cfg)
    for p in sorted(list_ports.comports(), key=lambda p: p.device):
        version = probe(p.device, cfg)
        if version:
            return p.device, version
    return None, None


def version_tuple(text):
    """(major, minor, patch) of the first vX.Y.Z in `text`, else None."""
    m = VERSION_RE.search(text or "")
    return tuple(int(x) for x in m.groups()) if m else None


def firmware_too_old(version, minimum: str) -> bool:
    """True only when both versions parse and the board's is lower; an
    unreadable version is left to the `bio rx` probe."""
    have, need = version_tuple(version), version_tuple(minimum)
    return have is not None and need is not None and have < need


def check_firmware(con: Console) -> None:
    """`bio rx 0` reads nothing and answers OK on v0.10.2+; older consoles
    answer ERR (no rx subcommand) or list their commands (no bio at all)."""
    reply, _ = con.command("bio rx 0", ("OK",))
    if reply != "OK":
        raise OldFirmware(reply)


def ms_since(t0: float) -> int:
    return round((time.monotonic() - t0) * 1000)


def run_one(con: Console, test: dict, clock_id: str, exp: dict) -> dict:
    cfg, clock = con.cfg, exp["clocks"][clock_id]
    res = {"test": test["id"], "clock": clock_id, "target_hz": clock["target_hz"],
           "expected": test["rx"][clock_id], "observed": [], "reads": [], "rx_ms": []}
    t0 = time.monotonic()
    con.expect("bio clear", ("CLEAR",))
    con.expect(f"bio clk {clock['target_hz']}", ("OK",))
    res.update(upload(con, (HERE / test["bin"]).read_bytes()))
    rx_i = 0
    for step in test["steps"]:
        if step == "tx":
            con.expect(f"bio tx {exp['sentinel']}", ("OK",))
            continue
        n = len(test["rx"][clock_id][rx_i]) + cfg["rx_extra_reads"]
        wait = cfg["reply_timeout_s"] + n * cfg["rx_timeout_s"]
        t_rx = time.monotonic()
        lines = con.expect(f"bio rx {n} {cfg['rx_timeout_s']}", ("OK",), wait)
        res["rx_ms"].append(ms_since(t_rx))
        words, reads = parse_rx(lines)
        res["observed"].append(words)
        res["reads"].append(reads)
        rx_i += 1
    con.expect("bio clear", ("CLEAR",))
    res["verdict"] = verdict(res, clock, cfg["rx_extra_reads"])
    res["elapsed_ms"] = ms_since(t0)
    return res


def verdict(res: dict, clock: dict, extra: int) -> str:
    """match / differs / unread (the console did not log every read) /
    other-clock (the board set a different quantum frequency)."""
    if res["reads"] != [len(e) + extra for e in res["expected"]]:
        return "unread"
    if res["quantum_hz"] is not None and res["quantum_hz"] != clock["actual_hz"]:
        return "other-clock"
    return "match" if res["observed"] == res["expected"] else "differs"


def score(results: list) -> dict:
    """The score card: how many test x clock readings match the RTL."""
    n = sum(1 for r in results if r.get("verdict") == "match")
    return {"match": n, "total": len(results), "line": f"{n} of {len(results)} readings match the RTL"}


def fmt_words(reads: list) -> str:
    return " | ".join(" ".join(w[-4:] if w.startswith("0x0000") else w for w in r) or "-" for r in reads)


def table(results: list) -> str:
    rows = [("test", "clock", "core", "quantum Hz", "RTL", "board", "ms", "verdict")]
    for r in results:
        rows.append((r["test"], r["clock"], str(r.get("core")), str(r.get("quantum_hz")),
                     fmt_words(r["expected"]), fmt_words(r["observed"]), str(r.get("elapsed_ms", "-")),
                     r.get("verdict", "stopped")))
    widths = [max(len(row[i]) for row in rows) for i in range(len(rows[0]))]
    return "\n".join("  ".join(c.ljust(w) for c, w in zip(row, widths)).rstrip() for row in rows)


def write_results(out_dir: Path, run_id: str, meta: dict, results: list, transcript: list) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    stem = out_dir / f"{meta['started'].replace(':', '').replace('-', '')}-{run_id}"
    doc = dict(meta, schema=SCHEMA, results=results, transcript=transcript)
    stem.with_suffix(".json").write_text(json.dumps(doc, indent=2) + "\n")
    head = [f"{k}: {v}" for k, v in meta.items()]
    text = "\n".join(head + ["", table(results), "", "transcript:"] + transcript) + "\n"
    stem.with_suffix(".txt").write_text(text)
    return stem.with_suffix(".txt")


def now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def run(args, exp: dict, meta: dict, results: list, transcript: list) -> int:
    cfg = exp["console"]
    device, version = find_port(cfg, args.port)
    meta.update(port=device, firmware=version)
    if device is None:
        print("No Dabao answered `ver xous` on any serial port. Is it plugged in, and is no other "
              "program (a terminal, bio-loader) holding the port?")
        meta["status"] = "no-port"
        return EXIT_PORT
    print(f"Dabao on {device}: {version or 'no answer to ver xous'}")
    try:
        ser = serial.Serial(device, cfg["baud"], timeout=0.1)
    except (serial.SerialException, OSError) as e:
        print(f"Cannot open {device}: {e}")
        meta["status"] = "no-port"
        return EXIT_PORT
    con = Console(ser, cfg, transcript)
    # A `bio clear` sent during `bio rx` is answered after the longest rx ends.
    longest = max(len(r) for t in exp["tests"] for c in t["rx"].values() for r in c)
    clear_wait = cfg["reply_timeout_s"] + cfg["rx_timeout_s"] * (longest + cfg["rx_extra_reads"])
    try:
        if firmware_too_old(version, cfg["min_firmware"]):
            raise OldFirmware(version)
        check_firmware(con)
        for test in exp["tests"]:
            if args.test and test["id"] not in args.test:
                continue
            for clock_id in exp["clocks"]:
                if args.clock and clock_id not in args.clock:
                    continue
                r = run_one(con, test, clock_id, exp)
                results.append(r)
                print(f"{r['test']:<12} {clock_id:<5} {r['verdict']:<11} {r['elapsed_ms']} ms")
        meta["status"] = "finished"
        return EXIT_MATCH if all(r["verdict"] == "match" for r in results) else EXIT_DIFFER
    except OldFirmware as e:
        print(f"This console is too old for the replay ({e}). Update the board to the official dabao-console "
              f"firmware {cfg['min_firmware']} or later ({cfg['firmware_help']}); do not use a "
              "self-built image. Nothing was changed on the board.")
        meta["status"] = "old-firmware"
        return EXIT_FIRMWARE
    except PortLost as e:
        print(f"The serial port went away ({e}). Plug the board back in and run again.")
        meta["status"] = "port-lost"
        return EXIT_PORT
    except NoReply as e:
        print(f"The console stopped answering: {e}")
        meta["status"] = "no-reply"
        return EXIT_DIFFER
    except KeyboardInterrupt:
        print("Interrupted; clearing the board.")
        meta["status"] = "interrupted"
        return EXIT_INTERRUPT
    finally:
        try:
            con.expect("bio clear", ("CLEAR",), clear_wait)
            meta["cleared"] = True
        except (PortLost, NoReply, KeyboardInterrupt):
            meta["cleared"] = False
        ser.close()


def main(argv: list | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--port", help="serial port (default: the first that answers `ver xous`)")
    ap.add_argument("--expected", default=str(HERE / "expected.json"))
    ap.add_argument("--out", default=str(HERE / "results"), help="results folder")
    ap.add_argument("--id", default="dabao", help="name part of the results files")
    ap.add_argument("--test", action="append", help="run only this test id (repeatable)")
    ap.add_argument("--clock", action="append", help="run only this clock id (repeatable)")
    args = ap.parse_args(argv)
    raw = Path(args.expected).read_bytes()
    exp = json.loads(raw)
    meta = {"started": now(), "expected": Path(args.expected).name,
            "expected_sha256": hashlib.sha256(raw).hexdigest(),
            "fclk_hz_assumed": exp["fclk_hz"], "rtl_sha256": exp["rtl_sha256"],
            "min_firmware": exp["console"]["min_firmware"],
            "host": f"{platform.system()} {platform.machine()}, Python {platform.python_version()}"}
    results, transcript = [], []
    try:
        rc = run(args, exp, meta, results, transcript)
    except KeyboardInterrupt:
        meta["status"], rc = "interrupted", EXIT_INTERRUPT
    meta["finished"] = now()
    meta["exit"] = rc
    meta["score"] = score(results)["line"]
    print()
    print(table(results))
    print(f"\nScore: {meta['score']}")
    txt = write_results(Path(args.out), args.id, meta, results, transcript)
    print(f"\nResults: {txt}")
    return rc


if __name__ == "__main__":
    sys.exit(main())
