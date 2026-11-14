#!/usr/bin/env python3
"""Apply upstream/patches to a fresh copy of bio-sim and run its sw/ tests.

The copy is made by upstream/patched.py (config/checker.toml); the tests are
bio-sim's own unittest files, the existing ones and the ones the patches add.
Exit status is the one of unittest.
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "upstream"))
import patched  # noqa: E402


def main() -> int:
    cfg = patched.load_cfg(ROOT)
    dst = patched.apply(ROOT, cfg)
    names = ", ".join(p.name for p in patched.patches(ROOT, cfg))
    print(f"upstream-test: {names} applied to {cfg['patched_dir']}")
    return subprocess.run([sys.executable, "-m", "unittest", "discover", "-s", ".", "-p", cfg["test_pattern"], "-q"],
                          cwd=dst / "sw").returncode


if __name__ == "__main__":
    sys.exit(main())
