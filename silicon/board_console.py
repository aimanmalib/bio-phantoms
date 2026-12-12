"""Serial line protocol of a Dabao and the probe that tells what is on a port.

Used by replay.py and pin_demo.py. Every value of the protocol (line ending,
waits, markers) comes from the `console` part of expected.json, which is
copied from config/silicon.toml by gen.py.

A Dabao can answer in two ways on its USB serial port:

  boot1   the boot loader (bao1x-boot/boot1/src/repl.rs). It echoes each
          character and runs a command only on CR; an unknown command gets
          "Command not recognized: <cmd>" and "Commands include: ...".
  Xous    dabao-console (apps-dabao/dabao-console/src/shell.rs). It runs a
          command on CR or LF, echoes "[console] <cmd>" and answers
          `ver xous` with "Xous version: <v>".

The probe opens the port, waits, drains what the board sends, wakes it with
one empty line, sends `ver xous` and keeps every byte it got, so a board that
does not answer can still be told apart: boot1, echo-only, silent, ...
"""
from __future__ import annotations

import re
import time

import serial
from serial.tools import list_ports

VERSION_PREFIX = "Xous version"
ERR_REPLY = "ERR"
NO_COMMAND_REPLY = "Commands:"
ECHO_PREFIX = "[console]"
LINE_END_RE = re.compile(rb"[\r\n]")
# Probe classes; the console can run the replay only for the first two.
RUNNABLE = ("xous", "xous-no-ver")
CLASSES = RUNNABLE + ("boot1", "echo-only", "garbage", "silent", "busy")


class PortLost(Exception):
    """The serial port stopped working."""


class NoReply(Exception):
    """No recognised reply within the timeout."""


class Console:
    """Line protocol of the board; every line in and out goes to `transcript`.

    Lines end with CR, LF or both; empty lines are skipped. Every byte read is also kept in `raw`; a
    line still without its end when a wait runs out goes to the transcript as
    "<raw> b'...'", so bytes a board sends without a line end are not lost."""

    def __init__(self, ser, cfg: dict, transcript: list):
        self.ser, self.cfg, self.transcript = ser, cfg, transcript
        self.buf = b""
        self.raw = bytearray()
        self.last_sent = None

    def _read(self) -> bytes:
        try:
            data = self.ser.read(self.ser.in_waiting or 1)
        except (serial.SerialException, OSError) as e:
            raise PortLost(str(e)) from e
        self.raw += data
        return data

    def _line(self, deadline: float):
        """Next non-empty line, or None after `deadline`."""
        while True:
            m = LINE_END_RE.search(self.buf)
            if m:
                raw, self.buf = self.buf[:m.start()], self.buf[m.end():]
                if raw.strip():
                    break
                continue
            if time.monotonic() > deadline:
                self.flush_partial()
                return None
            self.buf += self._read()
        text = raw.decode("ascii", errors="replace").strip()
        self.transcript.append("< " + text)
        return text

    def flush_partial(self) -> None:
        """Move bytes without a line end into the transcript as a raw entry."""
        if not self.buf:
            return
        part, self.buf = self.buf, b""
        note = repr(part[:self.cfg["raw_preview_bytes"]])
        if self.last_sent is not None and part.decode("ascii", errors="replace").strip() == self.last_sent:
            note += " (echo of the command, no line end)"
        self.transcript.append("<raw> " + note)

    def drain(self) -> None:
        """Read until the port is quiet for drain_s (at most drain_max_s)."""
        end = time.monotonic() + self.cfg["drain_max_s"]
        quiet = time.monotonic() + self.cfg["drain_s"]
        while time.monotonic() < min(quiet, end):
            if self._read():
                quiet = time.monotonic() + self.cfg["drain_s"]
        while self._line(time.monotonic()) is not None:
            pass

    def send(self, line: str) -> None:
        self.transcript.append("> " + line)
        self.last_sent = line
        try:
            self.ser.write((line + self.cfg["eol"]).encode("ascii"))
        except (serial.SerialException, OSError) as e:
            raise PortLost(str(e)) from e

    def command(self, line: str, ok: tuple, timeout: float | None = None) -> tuple:
        """Send one line, return (reply, other lines) once a line in `ok` (or
        "<ok>: ..."), "ERR..." or "Commands: ..." arrives. Raises NoReply after `timeout`."""
        self.send(line)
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


def port_info(device: str) -> dict:
    """What the operating system says about `device` (USB ids, serial number)."""
    p = next((p for p in list_ports.comports() if p.device == device), None)
    if p is None:
        return {"description": None, "hwid": None, "vid_pid": None, "serial_number": None}
    vid, pid = getattr(p, "vid", None), getattr(p, "pid", None)
    vid_pid = f"{vid:04X}:{pid:04X}" if isinstance(vid, int) and isinstance(pid, int) else None

    def text(name):
        value = getattr(p, name, None)
        return value if isinstance(value, str) else None
    return {"description": text("description"), "hwid": text("hwid"), "vid_pid": vid_pid,
            "serial_number": text("serial_number")}


def classify(version, raw: bytes, cfg: dict, sent: list) -> str:
    """Probe class from the `ver xous` reply and every byte received."""
    if version:
        return "xous"
    text = raw.decode("ascii", errors="replace")
    if any(m in text for m in cfg["boot1_markers"]):
        return "boot1"
    if any(m in text for m in cfg["xous_markers"]):
        return "xous-no-ver"
    if not raw:
        return "silent"
    rest = text
    for line in sent:
        if line:
            rest = rest.replace(line, "")
    return "echo-only" if not rest.strip() else "garbage"


def probe(device: str, cfg: dict) -> dict:
    """Open `device`, drain, wake, send `ver xous`; returns the diagnosis:
    port, class (CLASSES), version, OS port info, DTR/RTS, bytes received
    and their preview, and the transcript of the probe."""
    diag = {"port": device, "class": "busy", "version": None, **port_info(device),
            "dtr": None, "rts": None, "bytes": 0, "preview": "", "transcript": []}
    try:
        ser = serial.Serial(device, cfg["baud"], timeout=cfg["read_poll_s"], write_timeout=cfg["probe_timeout_s"])
    except (serial.SerialException, OSError, ValueError) as e:
        diag["error"] = str(e)
        return diag
    con = Console(ser, cfg, diag["transcript"])
    reply = None
    try:
        diag["dtr"], diag["rts"] = ser.dtr, ser.rts
        time.sleep(cfg["open_settle_s"])
        con.drain()
        if cfg["wake"]:
            con.send("")
            con.drain()
        reply, _ = con.command("ver xous", (VERSION_PREFIX,), cfg["probe_timeout_s"])
    except (NoReply, PortLost, serial.SerialException, ValueError) as e:
        if not isinstance(e, NoReply):
            diag["error"] = str(e)
    finally:
        ser.close()
    if reply and reply.startswith(VERSION_PREFIX):
        diag["version"] = reply
    raw = bytes(con.raw)
    diag["bytes"] = len(raw)
    diag["preview"] = repr(raw[:cfg["raw_preview_bytes"]])
    diag["class"] = classify(diag["version"], raw, cfg, ["", "ver xous"])
    return diag


# The only boot1 command the kit may send (whatever the config says).
BOOT1_SAFE = frozenset({"boot"})


def devices(cfg: dict) -> list:
    """USB serial ports, those named like a Dabao port (likely_ports) first."""
    likely = [x.lower() for x in cfg["likely_ports"]]

    def rank(p):
        name = p.device.lower()
        return next((i for i, x in enumerate(likely) if x in name), len(likely)), p.device
    return [p.device for p in sorted(list_ports.comports(), key=rank) if getattr(p, "vid", None) is not None]


def send_boot(device: str, cfg: dict) -> list:
    """Send the boot1 command (BOOT1_SAFE only) once on `device`; its transcript."""
    cmd = cfg["boot1_command"]
    if cmd not in BOOT1_SAFE:
        raise ValueError(f"the kit never sends {cmd!r} to the boot loader")
    transcript = []
    try:
        ser = serial.Serial(device, cfg["baud"], timeout=cfg["read_poll_s"], write_timeout=cfg["probe_timeout_s"])
    except (serial.SerialException, OSError, ValueError) as e:
        return [f"cannot open: {e}"]
    con = Console(ser, cfg, transcript)
    try:
        con.drain()
        con.send(cmd)
        con.drain()
    except (PortLost, serial.SerialException, OSError):
        transcript.append("port went away after the command")
    finally:
        try:
            ser.close()
        except (serial.SerialException, OSError):
            pass
    return transcript


def wait_ports(before: set, cfg: dict) -> list:
    """After `boot`: wait for the port list to change, then for a port to come
    back; returns the ports that were not there before (may be empty)."""
    start = time.monotonic()
    while time.monotonic() - start < cfg["boot_vanish_s"]:
        if set(devices(cfg)) != before:
            break
        time.sleep(cfg["read_poll_s"])
    else:
        return []
    while time.monotonic() - start < cfg["boot_wait_s"]:
        now = set(devices(cfg))
        if now - before or (now and now >= before):
            break
        time.sleep(cfg["read_poll_s"])
    time.sleep(cfg["open_settle_s"])
    return sorted(set(devices(cfg)) - before)


def better(best, diag):
    """The more telling of two probes (CLASSES order)."""
    if best is None or CLASSES.index(diag["class"]) < CLASSES.index(best["class"]):
        return diag
    return best


def find_board(cfg: dict, explicit: str | None, boot: bool = True, say=print):
    """(diagnosis, log). Probes `explicit` first, then every USB port, and
    stops at the first console that can run the replay; else keeps the most
    telling probe (boot1 before echo-only before silent ...). A board in boot1
    is sent `boot` (unless boot is False), at most boot_attempts times, and
    every port is probed again, since the Xous port may have another name.
    log = {"ports": [{port, class, bytes}], "boot": [{port, attempt, transcript}]};
    the diagnosis is None when there is no port at all."""
    log = {"ports": [], "boot": []}

    def scan(first):
        best = None
        for device in first + [d for d in devices(cfg) if d not in first]:
            diag = probe(device, cfg)
            log["ports"].append({"port": device, "class": diag["class"], "bytes": diag["bytes"]})
            say(f"  {device}: {diag['class']}, {diag['bytes']} bytes received")
            if diag["class"] in RUNNABLE:
                return diag
            best = better(best, diag)
        return best

    best = scan([explicit] if explicit else [])
    while boot and best is not None and best["class"] == "boot1" and len(log["boot"]) < cfg["boot_attempts"]:
        port = best["port"]
        say(BOOT1_NOTE.format(port=port, cmd=cfg["boot1_command"]))
        before = set(devices(cfg))
        sent = send_boot(port, cfg)
        log["boot"].append({"port": port, "attempt": len(log["boot"]) + 1, "transcript": sent})
        new = wait_ports(before, cfg)
        best = scan(new + [port])
    if best is not None:
        best["boot_sent"] = len(log["boot"])
    return best, log


BOOT1_NOTE = ("The Dabao on {port} is in its boot loader (boot1), not in the Xous console. Sending `{cmd}` "
              "as the official VS Code extension does, then looking for the board again.")

ADVICE = {
    "boot1": "The Dabao on {port} is in its boot loader (boot1), not in the Xous console: it answered "
             "`ver xous` with its own command list. {boot_note}Unplug and plug in the board again without "
             "pressing PROG, or type `boot` and Enter in a serial terminal on that port, then run the kit again.",
    "echo-only": "{port} echoed what the kit sent but never answered it ({bytes} bytes: {preview}). The board "
                 "may be in a mode without a console. Unplug and plug in the board again, then run the kit again.",
    "silent": "{port} opened, but the board sent 0 bytes, also after a wake-up line and `ver xous`. It may run "
              "an image without the USB console (for example one flashed from VS Code), or this is not the "
              "Dabao's port. Close other serial programs, unplug and plug in the board, and run again.",
    "garbage": "{port} answered with bytes the kit does not recognise ({bytes} bytes: {preview}). It may be "
               "another device. Run again with --port set to the Dabao's port.",
    "busy": "Cannot open {port} ({error}). Close any other program that holds it (a terminal, bio-loader, "
            "VS Code) and run again.",
}


def advice(diag: dict) -> str:
    """One paragraph for a probe that did not find a usable console."""
    sent = diag.get("boot_sent", 0)
    note = (f"The kit sent `boot` {sent} times and it stayed there. " if sent
            else "The kit did not send `boot` (--no-boot). ")
    text = ADVICE[diag["class"]].format(**{"error": "", "boot_note": note, **diag})
    return text + " What the board sent is in the probe part of the .txt file in results/; please share that file."
