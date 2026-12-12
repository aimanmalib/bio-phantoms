#!/usr/bin/env python3
"""Run the official and the patched bio-sim post-link checks on one BIO binary.

    python3 tools/check_bin.py build/demo/sw/stuck/stuck.bin

The binary is one written by bio-sim's clang2rustasm.py (`make demo` writes them under
build/demo/): its code-end footer is already stripped, so every byte up to --code-end
(default: the whole file) is code. The official check is bio_errata_check.py of the
pinned bio-sim checkout; the patched one is the same file with upstream/patches applied
(upstream/patched.py). Exit 0 when both checks ran, whatever they found.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import hackathon_scan  # noqa: E402

upstream_patched = hackathon_scan.upstream_patched


def verdict(mod, image: bytes, code_end: int) -> list[str]:
    """The issues one check reports, as bio_errata_check words them (empty = PASS)."""
    return [f"0x{pc:04x}=0x{word:08x} ({kind})" for pc, word, kind in mod.scan_linked_code(image, code_end)]


def lines(path: str, image: bytes, code_end: int, official, patched, commit: str, n_patches: int) -> list[str]:
    out = [f"{path}: {code_end} bytes of code"]
    for name, mod in ((f"official check (bio-sim {commit[:7]})", official),
                      (f"patched check ({n_patches} patches)", patched)):
        issues = verdict(mod, image, code_end)
        out.append(f"{name}: " + ("PASS" if not issues else "FAIL " + ", ".join(issues)))
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("binary")
    ap.add_argument("--code-end", type=lambda s: int(s, 0), help="bytes of code (default: file length)")
    args = ap.parse_args(argv)
    image = Path(args.binary).read_bytes()
    code_end = args.code_end if args.code_end is not None else len(image)
    official, patched = hackathon_scan.load_checks(ROOT)
    cfg = upstream_patched.load_cfg(ROOT)
    out = lines(args.binary, image, code_end, official, patched,
                upstream_patched.pinned_commit(ROOT), len(upstream_patched.patches(ROOT, cfg)))
    print("\n".join(out))
    return 0


if __name__ == "__main__":
    sys.exit(main())
