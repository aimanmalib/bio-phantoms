#!/usr/bin/env python3
"""Build the plain-C demo in demo/stuck/ with the unchanged upstream toolchain and simulate it.

Three builds go through bio-sim's own `zig build` flow (clang,
clang2rustasm.py, post-link errata check, objdump listing):

* the demo as written (`LED_PINS` = the value in demo/stuck/main.c),
* a control whose only change is a `#define LED_PINS` line from config/demo.toml, and
* the demo as written, built with bio-sim sw/ after the patches in upstream/patches.

All binaries then run in the pinned bio-sim image, watching the lowest LED pin.
The script writes demo/stuck/RESULTS.md (deterministic) and exits 1 if the
outcome is not: every build passes its post-link check, the demo build
contains a U-type instruction whose bits [19:15] name a phantom register, the
control and patched builds contain none, the demo pin never rises, and the
control and patched pins rise.

Settings: config/demo.toml. `make demo` runs `make fetch` first (upstream sources in build/).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import repro

sys.path.insert(0, str(repro.ROOT / "upstream"))
import patched as upstream_patched  # noqa: E402

ROOT = repro.ROOT
DEMO_DIR = ROOT / "demo" / "stuck"
LED_RE = re.compile(r"^\s*#define\s+LED_PINS\s+(0x[0-9A-Fa-f]+|\d+)[uU]?\b", re.M)
VERIFY_RE = re.compile(r"post-link errata:\s*(\w+)")
DIS_LINE_RE = re.compile(r"^\s*([0-9a-f]+):\s+([0-9a-f]{4,8})\s+(.*)$")


def led_pins(source: str) -> int:
    """Value of the first `#define LED_PINS` in a C source."""
    m = LED_RE.search(source)
    if not m:
        raise ValueError("no #define LED_PINS in source")
    return int(m.group(1), 0)


def lowest_pin(mask: int) -> int:
    if mask <= 0:
        raise ValueError("LED_PINS must be a non-zero mask")
    return (mask & -mask).bit_length() - 1


def control_source(source: str, define: str) -> str:
    """The demo source with one `#define` placed first (it wins over the #ifndef default)."""
    return f"#define {define}\n{source}"


def u_type_hits(image: bytes, opcodes: set[int], classes: dict[int, str]) -> list[tuple[int, int, int, str]]:
    """(pc, word, field, label) for each 32-bit U-type word whose bits [19:15] are in `classes`.

    Walks the image as RV32IMC: a half-word with low bits != 0b11 is a 16-bit instruction.
    """
    hits = []
    pc = 0
    while pc + 2 <= len(image):
        half = int.from_bytes(image[pc:pc + 2], "little")
        if half & 0x3 != 0x3:
            pc += 2
            continue
        if pc + 4 > len(image):
            break
        word = int.from_bytes(image[pc:pc + 4], "little")
        field = (word >> 15) & 0x1F
        if word & 0x7F in opcodes and field in classes:
            hits.append((pc, word, field, classes[field]))
        pc += 4
    return hits


def listing_lines(dis: str) -> list[str]:
    """Instruction lines of an objdump listing, without the file header."""
    out, started = [], False
    for line in dis.splitlines():
        if line.startswith("Disassembly of section"):
            started = True
        elif started and line.strip():
            out.append(line.rstrip())
    return out


def instruction_text(dis: str, pc: int) -> str:
    for line in listing_lines(dis):
        m = DIS_LINE_RE.match(line)
        if m and int(m.group(1), 16) == pc:
            return re.sub(r"\s+", " ", m.group(3).split("#")[0]).strip()
    return "?"


def sim_config(sim: dict, firmware: str, bit: int) -> dict:
    return {
        "fclk_mhz": sim["fclk_mhz"],
        "firmware": firmware,
        "load_core": sim["core"],
        "registers": [dict(r) for r in sim["registers"]],
        "start": {"cores": [sim["core"]], "restart": True, "clkdiv_restart": True},
        "monitor": [{"signal": sim["monitor_signal"], "bit": bit}],
        "run": {"max_cycles": sim["max_cycles"], "stop_on_trap": True},
    }


def toolchain_tag(cfg: dict) -> str:
    tc = cfg["toolchain"]
    h = hashlib.sha256((DEMO_DIR / "Dockerfile").read_bytes())
    for key in ("base_image", "ziglang_version", "ziglang_sha256"):
        h.update(tc[key].encode())
    return f"{tc['image_tag']}:{h.hexdigest()[:12]}"


def ensure_toolchain(cfg: dict, tag: str, image_build: str) -> None:
    docker = cfg["docker"]
    if subprocess.run([docker, "image", "inspect", tag], capture_output=True).returncode == 0:
        return
    tc = cfg["toolchain"]
    cmd = shlex.split(image_build) + [
        "-t", tag,
        "--build-arg", f"BASE_IMAGE={tc['base_image']}",
        "--build-arg", f"ZIGLANG_VERSION={tc['ziglang_version']}",
        "--build-arg", f"ZIGLANG_SHA256={tc['ziglang_sha256']}",
        str(DEMO_DIR),
    ]
    subprocess.run(cmd, check=True)


def build_script(modules: dict[str, str], build_args: list[str]) -> str:
    """Shell script for the toolchain container; modules maps a module to its sw tree."""
    args = " ".join(shlex.quote(a) for a in build_args)
    lines = ["set -u",
             "python3 -m ziglang version > /w/out/zig-version.txt",
             "riscv64-linux-gnu-objdump --version | head -n 1 > /w/out/objdump-version.txt"]
    for m, tree in modules.items():
        lines.append(f"(cd /w/{tree} && python3 -m ziglang build -Dmodule={m} {args})"
                     f" > /w/out/build-{m}.log 2>&1 || echo exit=$? >> /w/out/build-{m}.log")
    return "\n".join(lines) + "\n"


def evaluate(builds: dict[str, dict], demo: str, control: str, fixed: str | None = None) -> list[str]:
    """Problems with the outcome; empty when the demo shows what it is meant to show."""
    errs = []
    for name, b in builds.items():
        if b["verify"] != "PASS":
            errs.append(f"{name}: post-link check {b['verify']}")
        if b["obs"].selftest != "PASS":
            errs.append(f"{name}: harness self-test {b['obs'].selftest}")
        if b["obs"].cycles is None:
            errs.append(f"{name}: simulation did not finish")
    if not builds[demo]["hits"]:
        errs.append(f"{demo}: compiler emitted no U-type instruction with a phantom rs1 field")
    if builds[control]["hits"]:
        errs.append(f"{control}: control build also has a phantom rs1 field")
    if builds[demo]["obs"].mark_a != repro.NONE:
        errs.append(f"{demo}: LED pin rose at cycle {builds[demo]['obs'].mark_a}")
    for name in (control, fixed) if fixed else (control,):
        if builds[name]["obs"].mark_a == repro.NONE:
            errs.append(f"{name}: LED pin never rose")
    if fixed and builds[fixed]["hits"]:
        errs.append(f"{fixed}: patched build still has a phantom rs1 field")
    return errs


def render(builds: dict[str, dict], demo: str, meta: dict) -> str:
    rows = [
        "# Demo results",
        "",
        "Generated by `tools/demo_stuck.py` (`make demo`); do not edit by hand.",
        "",
        f"- bio-sim `sw/` at `{meta['commit']}`, copied unchanged; the demo is added as one module directory."
        f" The `{meta['fixed']}` build uses a second copy with {meta['patches']} applied.",
        f"- Toolchain: zig `{meta['zig']}`, `{meta['objdump']}` (image from `demo/stuck/Dockerfile`).",
        f"- Simulator: `{meta['image']}`, `fclk_mhz` {meta['sim']['fclk_mhz']}, core {meta['sim']['core']}, "
        + ", ".join(f"`{r['name']}` = `{r['value']}`" for r in meta["sim"]["registers"]) + ".",
        "",
        "## Build and run",
        "",
        "| Build | bio-sim tools | `LED_PINS` | Post-link check | U-type words with a phantom rs1 field"
        " | Pin watched | First rise (cycle) | Cycle limit |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for name, b in builds.items():
        hits = "; ".join(f"`0x{pc:04x}: {b['insn'][pc]}` (field {f}, {label})"
                         for pc, _w, f, label in b["hits"]) or "none"
        rows.append(f"| {name} | {b['tools']} | `0x{b['pins']:08X}` | {b['verify']} | {hits}"
                    f" | `{meta['sim']['monitor_signal']}[{b['pin']}]` | {b['obs'].mark_a}"
                    f" | {meta['sim']['max_cycles']} |")
    for name in (demo, meta["fixed"]):
        rows += ["", f"## Listing of the `{name}` build (`{name}.dis`, register names from bio-sim)", "",
                 "```text", *builds[name]["listing"], "```"]
    rows.append("")
    return "\n".join(rows)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--config", default="config/demo.toml")
    args = ap.parse_args(argv)

    cfg = repro.load_toml(ROOT / args.config)
    up = repro.load_toml(ROOT / "config/upstream.toml")
    sim = cfg["sim"]
    upstream = ROOT / cfg["upstream_dir"]
    commit = subprocess.run(["git", "-C", str(upstream), "rev-parse", "HEAD"],
                            capture_output=True, text=True).stdout.strip()
    if commit != up["bio_sim"]["commit"]:
        print(f"demo: {upstream} is at '{commit or 'missing'}', pinned"
              f" {up['bio_sim']['commit']}; run `make fetch`", file=sys.stderr)
        return 2

    work = ROOT / cfg["work_dir"]
    shutil.rmtree(work, ignore_errors=True)
    shutil.copytree(upstream / "sw", work / "sw", ignore=shutil.ignore_patterns(".zig-cache", "zig-out"))
    fixed_tree = upstream_patched.apply(ROOT) / "sw"
    shutil.copytree(fixed_tree, work / "sw-patched", ignore=shutil.ignore_patterns(".zig-cache", "zig-out"))
    for sub in ("home", "out", "t"):
        (work / sub).mkdir()
    demo, control, fixed = cfg["module"], cfg["control_module"], cfg["patched_module"]
    source = (DEMO_DIR / "main.c").read_text()
    sources = {demo: source, control: control_source(source, cfg["control_define"]), fixed: source}
    trees = {demo: "sw", control: "sw", fixed: "sw-patched"}
    tools = {demo: "unchanged", control: "unchanged", fixed: "patched"}
    for name, text in sources.items():
        (work / trees[name] / name).mkdir()
        (work / trees[name] / name / "main.c").write_text(text)

    tag = toolchain_tag(cfg)
    ensure_toolchain(cfg, tag, os.environ.get("IMAGE_BUILD", "docker build"))
    uid = f"{os.getuid()}:{os.getgid()}"
    (work / "build.sh").write_text(build_script(trees, cfg["toolchain"]["build_args"]))
    subprocess.run([cfg["docker"], "run", "--rm", f"--cpus={cfg['cpus']}", "--network", "none",
                    "--user", uid, "-e", "HOME=/w/home", "-v", f"{work}:/w", "--entrypoint", "sh",
                    tag, "/w/build.sh"], check=True, timeout=sim["container_timeout_s"])

    classes = {int(k): v for k, v in cfg["phantom_rs1"].items()}
    builds = {}
    for name, text in sources.items():
        pins = led_pins(text)
        mod = work / trees[name] / name
        binf, dis = mod / f"{name}.bin", mod / f"{name}.dis"
        log = (work / "out" / f"build-{name}.log").read_text(errors="replace")
        m = VERIFY_RE.search(log)
        image = binf.read_bytes() if binf.exists() else b""
        dis_text = dis.read_text(errors="replace") if dis.exists() else ""
        hits = u_type_hits(image, set(cfg["u_type_opcodes"]), classes)
        builds[name] = {"pins": pins, "pin": lowest_pin(pins), "verify": m.group(1) if m else "missing",
                        "tools": tools[name],
                        "hits": hits, "insn": {pc: instruction_text(dis_text, pc) for pc, *_ in hits},
                        "listing": listing_lines(dis_text)}
        (work / "t" / f"{name}.jsonc").write_text(
            json.dumps(sim_config(sim, f"{trees[name]}/{name}/{name}.bin", builds[name]["pin"])) + "\n")

    bio_sim = up["bio_sim"]["image"]
    entry = repro.ensure_image(cfg["docker"], bio_sim)
    cases = [SimpleNamespace(id=n) for n in sources]
    (work / "run.sh").write_text(repro.container_script(cases, entry, up["bio_sim"]["image_rtl_dir"],
                                                        up["rtl_sha256"]))
    repro.run_container({**cfg, "container_timeout_s": sim["container_timeout_s"]}, bio_sim, work)
    errors = [f"rtl: {e}" for e in repro.check_rtl((work / "out/rtl.sha256").read_text(), up["rtl_sha256"])]
    for name in sources:
        builds[name]["obs"] = repro.parse_log((work / "out" / f"{name}.log").read_text(errors="replace"))
    errors += evaluate(builds, demo, control, fixed)

    patch_names = [p.name for p in upstream_patched.patches(ROOT, upstream_patched.load_cfg(ROOT))]
    meta = {"commit": commit, "image": bio_sim, "sim": sim, "fixed": fixed,
            "patches": ", ".join(f"`upstream/patches/{n}`" for n in patch_names),
            "zig": (work / "out/zig-version.txt").read_text().strip(),
            "objdump": (work / "out/objdump-version.txt").read_text().strip()}
    (ROOT / cfg["results"]).write_text(render(builds, demo, meta))
    for name, b in builds.items():
        print(f"demo {name}: check {b['verify']}, {len(b['hits'])} phantom U-type word(s),"
              f" pin {b['pin']} first rise {b['obs'].mark_a}")
    for e in errors:
        print(f"  FAIL {e}", file=sys.stderr)
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
