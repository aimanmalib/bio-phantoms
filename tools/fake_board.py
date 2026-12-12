#!/usr/bin/env python3
"""Run the board kit (silicon/run.sh) against the fake console, not a board.

    python3 tools/fake_board.py [replay.py arguments ...]

tests/fake_console.py opens a pseudo-terminal that answers like dabao-console's `bio`
command with the words of silicon/expected.json, so the whole kit path (upload, reload,
reads, score, clear) runs without a Dabao. This shows how the kit behaves; it says
nothing about silicon. The results files go to a temporary folder and are deleted,
never to silicon/results/. Needs pyserial, like the kit.
"""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SILICON = ROOT / "silicon"
sys.path.insert(0, str(ROOT / "tests"))
from fake_console import FakeConsole  # noqa: E402

BANNER = "fake console (tests/fake_console.py) on {port}: answers come from silicon/expected.json, not a board"


def main(argv: list[str] | None = None) -> int:
    extra = list(sys.argv[1:] if argv is None else argv)
    expected = json.loads((SILICON / "expected.json").read_text())
    with tempfile.TemporaryDirectory() as out, FakeConsole(expected, SILICON, "pass") as fake:
        print(BANNER.format(port=fake.port), flush=True)
        return subprocess.run(["sh", str(SILICON / "run.sh"), "--port", fake.port, "--out", out,
                               "--id", "fake-console", *extra]).returncode


if __name__ == "__main__":
    sys.exit(main())
