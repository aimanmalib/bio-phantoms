#!/usr/bin/env python3
"""Put the C demo (demo/stuck/) in the board kit, on named Dabao header pins.

`--write` (make board-demo, after make demo) copies the three binaries `make
demo` built into silicon/demo/ and writes silicon/demo/demo.json from
config/board_demo.toml: for each build the pins `bio pin` claims (its LED
pins that the stock console allows and the Dabao routes to the header), the
pin to watch with its header name and number and the nearest ground pin, and
the level to expect. silicon/pin_demo.py reads only that JSON.

`--check` (in make check, no container, no network) fails when demo.json is
not what --write would produce from the tracked binaries, a binary does not
match its hash, or a probe pin is not one of the build's LED pins, allowed
by the console and routed. When the `make demo` outputs exist it also fails
when they differ from the tracked binaries.

`--sim` (make board-demo-sim, needs Docker) runs each tracked binary in the
pinned bio-sim image with the demo's simulation settings, once per claimed
pin, and fails when a pin does not do what `expect` says (high: it rises
within the cycle limit; low: it never rises).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))
from demo_stuck import led_pins, control_source  # noqa: E402

CONFIG = ROOT / "config" / "board_demo.toml"
DEMO_CONFIG = ROOT / "config" / "demo.toml"
DEMO_SOURCE = ROOT / "demo" / "stuck" / "main.c"
SCHEMA = "bio-phantoms.pin-demo-kit.v1"


def load(path: Path = CONFIG) -> dict:
    with path.open("rb") as f:
        return tomllib.load(f)


def build_masks(demo_cfg: dict, source: str) -> dict:
    """LED_PINS of each build, read from the demo source and config/demo.toml."""
    unchanged = led_pins(source)
    return {"stuck": unchanged,
            "control": led_pins(control_source(source, demo_cfg["control_define"])),
            "patched": unchanged}


def nearest_ground(pin: int, grounds: list) -> int:
    return min(grounds, key=lambda g: (abs(g - pin), g))


def plan(cfg: dict, masks: dict, binaries: dict) -> dict:
    """The manifest silicon/pin_demo.py reads. `binaries` maps build id to bytes."""
    header = {h["bio"]: h for h in cfg["header"]}
    allowed = set(cfg["console_allowed"])
    builds, errs = [], []
    for b in cfg["build"]:
        mask = masks[b["id"]]
        led = [bit for bit in range(32) if mask >> bit & 1]
        claim = [bit for bit in led if bit in allowed and bit in header]
        probe = b["probe"]
        if probe not in led:
            errs.append(f"{b['id']}: probe GPIO {probe} is not one of its LED pins {led}")
        if probe not in claim:
            errs.append(f"{b['id']}: probe GPIO {probe} is not allowed by the console or not on the header")
        if b["expect"] not in ("low", "high"):
            errs.append(f"{b['id']}: expect must be low or high")
        if errs:
            continue
        data = binaries[b["id"]]
        h = header[probe]
        builds.append({
            "id": b["id"], "bin": f"{b['id']}.bin", "bytes": len(data),
            "sha256": hashlib.sha256(data).hexdigest(), "led_pins": f"0x{mask:08X}",
            "claim": claim, "expect": b["expect"], "meaning": b["meaning"],
            "probe": {"gpio": probe, "name": h["name"], "header_pin": h["pin"],
                      "ground_pin": nearest_ground(h["pin"], cfg["ground_pins"])},
        })
    if errs:
        raise ValueError("; ".join(errs))
    return {"schema": SCHEMA, "clock_hz": cfg["clock_hz"], "pinout_source": cfg["pinout_source"],
            "builds": builds}


def render(manifest: dict) -> str:
    return json.dumps(manifest, indent=2) + "\n"


def inputs() -> dict:
    with DEMO_CONFIG.open("rb") as f:
        demo_cfg = tomllib.load(f)
    return build_masks(demo_cfg, DEMO_SOURCE.read_text())


def write(cfg: dict) -> int:
    out = ROOT / cfg["out_dir"]
    missing = [b["source"] for b in cfg["build"] if not (ROOT / b["source"]).is_file()]
    if missing:
        print(f"board-demo: run `make demo` first (missing {', '.join(missing)})")
        return 1
    out.mkdir(parents=True, exist_ok=True)
    binaries = {}
    for b in cfg["build"]:
        binaries[b["id"]] = (ROOT / b["source"]).read_bytes()
        shutil.copyfile(ROOT / b["source"], out / f"{b['id']}.bin")
    (ROOT / cfg["manifest"]).write_text(render(plan(cfg, inputs(), binaries)))
    print(f"board-demo: wrote {cfg['manifest']} and {len(binaries)} binaries")
    return 0


def check(cfg: dict) -> list:
    out = ROOT / cfg["out_dir"]
    errs = []
    try:
        binaries = {b["id"]: (out / f"{b['id']}.bin").read_bytes() for b in cfg["build"]}
        want = render(plan(cfg, inputs(), binaries))
    except (OSError, ValueError) as e:
        return [str(e)]
    if (ROOT / cfg["manifest"]).read_text() != want:
        errs.append(f"{cfg['manifest']} is stale: run make board-demo")
    for b in cfg["build"]:
        built = ROOT / b["source"]
        if built.is_file() and built.read_bytes() != binaries[b["id"]]:
            errs.append(f"{b['source']} differs from {cfg['out_dir']}/{b['id']}.bin: run make board-demo")
    return errs


def simulate(cfg: dict) -> int:
    import repro
    from types import SimpleNamespace
    from demo_stuck import sim_config
    with DEMO_CONFIG.open("rb") as f:
        demo_cfg = tomllib.load(f)
    with (ROOT / "config" / "upstream.toml").open("rb") as f:
        up = tomllib.load(f)
    kit = json.loads((ROOT / cfg["manifest"]).read_text())
    work = ROOT / "build" / "board-demo-sim"
    shutil.rmtree(work, ignore_errors=True)
    (work / "t").mkdir(parents=True)
    (work / "out").mkdir()
    cases = []
    for b in kit["builds"]:
        shutil.copyfile(ROOT / cfg["out_dir"] / b["bin"], work / b["bin"])
        for bit in b["claim"]:
            case = SimpleNamespace(id=f"{b['id']}-gpio{bit}", build=b, bit=bit)
            (work / "t" / f"{case.id}.jsonc").write_text(
                json.dumps(sim_config(demo_cfg["sim"], f"/work/{b['bin']}", bit)) + "\n")
            cases.append(case)
    image = up["bio_sim"]["image"]
    entry = repro.ensure_image(demo_cfg["docker"], image)
    (work / "run.sh").write_text(repro.container_script(cases, entry, up["bio_sim"]["image_rtl_dir"],
                                                        up["rtl_sha256"]))
    repro.run_container({**demo_cfg, "container_timeout_s": demo_cfg["sim"]["container_timeout_s"]}, image, work)
    errs = repro.check_rtl((work / "out" / "rtl.sha256").read_text(), up["rtl_sha256"])
    for c in cases:
        obs = repro.parse_log((work / "out" / f"{c.id}.log").read_text(errors="replace"))
        rise = obs.mark_a
        ok = obs.cycles is not None and (rise != repro.NONE) == (c.build["expect"] == "high")
        print(f"board-demo: {c.id:<16} expect {c.build['expect']:<4} first rise {rise}"
              f"{'' if ok else '  DIFFERS'}")
        if not ok:
            errs.append(c.id)
    print(f"board-demo: {len(cases) - len(errs)} of {len(cases)} pins as expected")
    return 1 if errs else 0


def main(argv: list | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--check", action="store_true", help="compare instead of writing")
    ap.add_argument("--sim", action="store_true", help="run the tracked binaries in bio-sim")
    args = ap.parse_args(argv)
    cfg = load()
    if args.sim:
        return simulate(cfg)
    if not args.check:
        return write(cfg)
    errs = check(cfg)
    for e in errs:
        print(f"board-demo: {e}")
    if not errs:
        print(f"board-demo: {cfg['manifest']} and the binaries are current")
    return 1 if errs else 0


if __name__ == "__main__":
    sys.exit(main())
