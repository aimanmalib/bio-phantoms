"""A pseudo-terminal that answers like dabao-console's `bio` command.

It follows apps-dabao/dabao-console/src/cmds/bio.rs: 70-byte base64 chunks
with a CRC-32 check, `bio pad` -> SUCCESS, `bio reload` logging the quantum
frequency, `bio rx <n> <s>` logging each read as a bare hex word (or
"timeout" and then the empty register), `bio tx`, `bio clear` -> CLEAR.
Each log line has the console format "INFO:module: msg (file:line)".

The program the host uploaded is looked up in silicon/expected.json by its
bytes; its words for the current clock are what `bio rx` returns, so the
passing path of silicon/replay.py can be tested without a board.

Modes: pass, differ (last word of every read changed), halt (every read times
out), old (no `bio rx`: ERR, like a console before v0.10.2), oldver (reports
v0.10.1 and otherwise answers like pass), nobio (no `bio`
command), vanish (port closes at the first `bio rx`), slow (each timed-out
read takes its real time, so a test can press Ctrl-C during it).
"""
from __future__ import annotations

import base64
import os
import pty
import select
import struct
import threading
import time
import tty
import zlib

MODULE = "dabao_console::cmds::bio"
SOURCE = "apps-dabao/dabao-console/src/cmds/bio.rs"
EMPTY_REGISTER = "0"
CODE_BYTES = 0xF00
POLL_S = 0.05
VERSION = "v0.10.2-fake"
OLD_VERSION = "v0.10.1-fake"


class FakeConsole:
    def __init__(self, expected: dict, bins_dir, mode: str = "pass", programs: dict | None = None):
        self.exp, self.mode = expected, mode
        self.bins = {t["id"]: (bins_dir / t["bin"]).read_bytes() for t in expected["tests"]}
        # Other programs `bio reload` accepts (name -> bytes): they start and
        # push nothing, like the demo binaries in silicon/demo/.
        self.programs = programs or {}
        self.pins: list[int] = []
        self.loaded: list[tuple[str, int, list[int]]] = []  # (program, clk, pins) per reload
        cfg = expected["console"]
        self.idx_bytes, self.data_bytes = cfg["chunk_index_bytes"], cfg["chunk_data_bytes"]
        self.received: list[str] = []
        self.chunks: dict[int, bytes] = {}
        self.clk = 0
        self.running = None  # (test, clock id, rx step index)
        self.master, slave = pty.openpty()
        tty.setraw(slave)
        self.port = os.ttyname(slave)
        self._slave = slave
        self._stop = False
        self.thread = threading.Thread(target=self._serve, daemon=True)

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *exc):
        self._stop = True
        self.close_master()
        self.thread.join(timeout=5)
        os.close(self._slave)

    def close_master(self):
        if self.master is not None:
            fd, self.master = self.master, None
            os.close(fd)

    # -- wire ----------------------------------------------------------------
    def _say(self, *lines: str):
        if self.master is not None:
            os.write(self.master, "".join(f"{x}\r\n" for x in lines).encode())

    def _log(self, msg: str):
        self._say(f"INFO:{MODULE}: {msg} ({SOURCE}:1)")

    def _serve(self):
        buf = b""
        while not self._stop and self.master is not None:
            try:
                ready, _, _ = select.select([self.master], [], [], POLL_S)
                data = os.read(self.master, 4096) if ready else b""
            except (OSError, TypeError, ValueError):
                return
            buf += data
            while b"\n" in buf:
                raw, buf = buf.split(b"\n", 1)
                line = raw.decode().strip()
                self.received.append(line)
                self._say(f"[console] {line}")
                try:
                    self._handle(line)
                except OSError:
                    return

    # -- commands ------------------------------------------------------------
    def _handle(self, line: str):
        verb, _, args = line.partition(" ")
        if verb == "ver":
            self._say(f"Xous version: {OLD_VERSION if self.mode == 'oldver' else VERSION}")
        elif verb != "bio" or self.mode == "nobio":
            self._say("Commands: ver, echo, test")
        elif args == "clear":
            self.chunks, self.clk, self.running, self.pins = {}, 0, None, []
            self._say("CLEAR")
        elif args.startswith("pin"):
            self.pins = [int(p) for p in args.split()[1:]]
            self._say("OK")
        elif args.startswith("clk"):
            self.clk = int(args.split()[1])
            self._say("OK")
        elif args == "pad":
            self._say("SUCCESS")
        elif args == "reload":
            self._reload()
        elif args.startswith("rx") and self.mode != "old":
            self._rx(args.split()[1:])
        elif args.startswith("tx") and self.mode != "old":
            self._log(args.split()[1].lower().removeprefix("0x").lstrip("0") or "0")
            self._say("OK")
        else:
            self._chunk(args)

    def _chunk(self, b64: str):
        try:
            wire = base64.b64decode(b64, validate=True)
        except ValueError:
            return self._say("ERR")
        body = self.idx_bytes + self.data_bytes
        if len(wire) != body + 4 or zlib.crc32(wire[:body]) != struct.unpack(">I", wire[body:])[0]:
            return self._say("ERR")
        index = int.from_bytes(wire[:self.idx_bytes], "big")
        self.chunks[index] = wire[self.idx_bytes:body]
        self._say("SUCCESS" if len(self.chunks) == CODE_BYTES // self.data_bytes else "OK")

    def _reload(self):
        code = bytearray(CODE_BYTES)
        for i, data in self.chunks.items():
            code[i * self.data_bytes:(i + 1) * self.data_bytes] = data
        test = next((t for t in self.exp["tests"]
                     if code.startswith(self.bins[t["id"]]) and not any(code[len(self.bins[t["id"]]):])), None)
        other = next((n for n, b in self.programs.items() if code.startswith(b) and not any(code[len(b):])), None)
        if other is not None:
            self.loaded.append((other, self.clk, list(self.pins)))
            self._log(f"Finalized pin spec {self.pins}")
            return self._say("BIO load successful")
        clock = next((k for k, c in self.exp["clocks"].items() if c["target_hz"] == self.clk), None)
        if test is None or clock is None:
            return self._say("ERR NoCode")
        self.running = [test, clock, 0]
        self._log(f"Actual quantum frequency: {self.exp['clocks'][clock]['actual_hz']}Hz")
        self._log("Set core to run ResourceGrant { grant_id: 1, cores: [Core0], fifos: [Fifo0] }")
        self._say("BIO load successful")

    def _rx(self, argv: list):
        n = int(argv[0]) if argv else 1
        secs = int(argv[1]) if len(argv) > 1 else 1
        words = []
        if self.running and n:
            test, clock, step = self.running
            reads = test["rx"][clock]
            words = [int(w, 16) for w in reads[step]] if step < len(reads) else []
            self.running[2] += 1
            if self.mode == "differ" and words:
                words[-1] ^= 1
        if n and self.mode == "vanish":
            self.close_master()
            return
        if self.mode == "halt":
            words = []
        self._log("BIO core 0 debug")
        for i in range(n):
            if i < len(words):
                self._log(f"{words[i]:x}")
            else:
                if self.mode == "slow":
                    time.sleep(secs)
                self._log("timeout")
                self._log(EMPTY_REGISTER)
        self._say("OK")
