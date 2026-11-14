"""Make the patched copy of bio-sim sw/ and load its post-link check.

    apply(root, cfg) -> Path     fresh copy of the pinned checkout with the
                                 patches of upstream/patches applied
    load(root, cfg)  -> module   bio_errata_check from that copy
    kinds(module, word) -> list  what the check reports for one word alone

The pinned checkout comes from tools/fetch-upstream.sh (fetched here when it
is missing). Settings: config/checker.toml.
"""
from __future__ import annotations

import importlib.util
import os
import shutil
import subprocess
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
# Git variables from an outer hook would point git at the wrong repository.
GIT_ENV = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}


def load_cfg(root: Path = ROOT) -> dict:
    return tomllib.loads((root / "config/checker.toml").read_text())


def pinned_commit(root: Path = ROOT) -> str:
    return tomllib.loads((root / "config/upstream.toml").read_text())["bio_sim"]["commit"]


def head(path: Path) -> str:
    out = subprocess.run(["git", "-C", str(path), "rev-parse", "HEAD"], capture_output=True, text=True)
    return out.stdout.strip() if out.returncode == 0 else ""


def patches(root: Path, cfg: dict) -> list[Path]:
    found = sorted((root / cfg["patches_dir"]).glob("*.patch"))
    if not found:
        raise RuntimeError(f"no patches in {cfg['patches_dir']}")
    return found


def apply(root: Path = ROOT, cfg: dict | None = None) -> Path:
    """Copy the pinned checkout to patched_dir and apply every patch (git apply)."""
    cfg = cfg or load_cfg(root)
    src, dst = root / cfg["upstream_dir"], root / cfg["patched_dir"]
    if head(src) != pinned_commit(root):
        subprocess.run(["bash", str(root / "tools/fetch-upstream.sh"), "bio_sim"], check=True)
    if head(src) != pinned_commit(root):
        raise RuntimeError(f"{src} is not at the pinned bio-sim commit")
    shutil.rmtree(dst, ignore_errors=True)
    shutil.copytree(src, dst, ignore=shutil.ignore_patterns(".git", ".zig-cache", "zig-out", "__pycache__"))
    # The copy gets its own git directory: `git apply` inside another work tree
    # would resolve the paths against that tree and skip them.
    subprocess.run(["git", "init", "-q", "."], cwd=dst, check=True, env=GIT_ENV)
    for p in patches(root, cfg):
        subprocess.run(["git", "apply", "--whitespace=nowarn", str(p)], cwd=dst, check=True, env=GIT_ENV)
        # Fails unless every hunk of the patch is now in the copy.
        subprocess.run(["git", "apply", "--reverse", "--check", str(p)], cwd=dst, check=True, env=GIT_ENV)
    return dst


def load(root: Path = ROOT, cfg: dict | None = None, fresh: bool = False):
    """bio_errata_check from the patched copy (made when missing or when fresh)."""
    cfg = cfg or load_cfg(root)
    path = root / cfg["patched_dir"] / "sw" / "bio_errata_check.py"
    if fresh or not path.exists():
        apply(root, cfg)
    spec = importlib.util.spec_from_file_location("bio_errata_check_patched", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def kinds(mod, word: int) -> list[str]:
    """Kinds the check reports for the word placed alone at pc 0. A word the
    check refuses (for example a 48-bit encoding) gives `rejected`."""
    image = (word & 0xFFFF).to_bytes(2, "little") if word & 3 != 3 else word.to_bytes(4, "little")
    try:
        return sorted({k for _pc, _w, k in mod.scan_linked_code(image, len(image))})
    except ValueError:
        return ["rejected"]
