#!/usr/bin/env python3
"""Bounded formal check of the BIO core (`make formal-find`).

Builds DUT-F in build/formal/: the pinned picorv32.v with formal/checker.patch
applied (assertions, assumptions and covers inside `ifdef FORMAL_BIO only) and
the picorv32_regs_bio module cut out of bio_bdma.sv, both from `make fetch`
and hash-checked first. Core parameters come from spec/bio_params.json.
SymbiYosys runs in the image from formal/Dockerfile:

  find  cover mode: one cover per phantom class (config/formal.toml [covers]);
        each reached cover gives the shortest instruction stream from reset.
  raw   bmc mode with A1-A3 asserted: expected to fail (the errata exist).
  clean bmc mode with A1-A3 asserted outside the errata predicate, which is
        generated from the sweep map (tools/formal_predicate.py): expected to
        pass (`make crosscheck`, see tools/formal_cross.py).
  cross cover mode: one cover per predicate clause, reached only when that
        clause alone permits a flagged strobe.

Each witness is exported to results/formal-find.json as the instruction word,
the step it was reached in and a per-step trace of a few signals; the word is
checked with spec/bio_spec.py against the class the cover names.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import re
import shlex
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "spec"))
sys.path.insert(0, str(ROOT / "tools"))
import bio_spec  # noqa: E402
import formal_predicate  # noqa: E402

# The spec mirror uses a package and packed structs: read with the slang plugin
# of the same OSS CAD Suite; the core and the checker with Yosys' own frontend
# (formal mode: $initstate, labelled covers).
SPEC_SV = ["formal/bio_spec_pkg.sv", "formal/bio_spec.sv"]
COVER_PREFIX = "fb_"


def load_cfg() -> dict:
    return tomllib.loads((ROOT / "config/formal.toml").read_text())


def extract_module(text: str, name: str) -> tuple[int, int, str]:
    """Return (first line, last line, text) of `module name` ... `endmodule` (1-based)."""
    lines = text.split("\n")
    start = next(i for i, ln in enumerate(lines) if re.match(rf"module\s+{re.escape(name)}\b", ln))
    end = next(i for i in range(start, len(lines)) if lines[i].startswith("endmodule"))
    return start + 1, end + 1, "\n".join(lines[start:end + 1]) + "\n"


def localparam(text: str, name: str) -> int:
    m = re.search(rf"localparam\s+{re.escape(name)}\s*=\s*([^;]+);", text)
    if not m:
        raise ValueError(f"localparam {name} not found")
    v = m.group(1).strip().replace("_", "")
    sized = re.fullmatch(r"\d*'([hdb])\s*([0-9a-fA-F]+)", v)
    if sized:
        return int(sized.group(2), {"h": 16, "d": 10, "b": 2}[sized.group(1)])
    return int(v, 0)


def core_params(params: dict, mem_size: int) -> dict[str, int]:
    """Resolve spec/bio_params.json values; the two expressions use MEM_SIZE_BYTES."""
    exprs = {"PC_SIZE_BITS": math.ceil(math.log2(mem_size)), "MEM_SIZE_BYTES - 1": mem_size - 1}
    out = {}
    for k, v in params.items():
        out[k] = v if isinstance(v, int) else exprs[v] if v in exprs else exprs[str(v)] if str(v) in exprs else None
        if out[k] is None:
            raise ValueError(f"cannot resolve parameter {k} = {v!r}")
    return out


def sby_text(cfg: dict, params: dict[str, int], files: list[str]) -> str:
    f, d, c, x = cfg["find"], cfg["define"], cfg["clean"], cfg["cross"]
    regs = {"FIFO": min(bio_spec.FIFO_REGS), "QUANTUM": bio_spec.QUANTUM_REG, "EVENT": bio_spec.EVENT_WAIT_REG}
    defs = " ".join(f"-D {d}_{k}={v}" for k, v in regs.items())
    read = f"read -formal -sv -D {d} -D {d}_MEM_WAIT={f['mem_wait_max']} {defs}"
    spec = " ".join(Path(x).name for x in SPEC_SV)
    names = " ".join(Path(x).name for x in files if x not in [Path(s).name for s in SPEC_SV])
    chparams = "\n".join(f"chparam -set {k} {v} {cfg['core_module']}" for k, v in params.items())
    return f"""[tasks]
find
raw
clean
cross

[options]
find: mode {f['mode']}
find: depth {f['depth']}
raw: mode bmc
raw: depth {f['raw_depth']}
raw: expect fail
clean: mode bmc
clean: depth {c['depth']}
cross: mode cover
cross: depth {x['depth']}

[engines]
{f['engine']}

[script]
plugin -i slang
read_slang {spec} --top bio_spec
find: {read} {names}
raw: {read} -D {d}_ASSERT {names}
clean: {read} -D {d}_ERRATA -D {d}_CLEAN {names}
cross: {read} -D {d}_ERRATA -D {d}_CROSS {names}
{chparams}
prep -top {cfg['core_module']}

[files]
""" + "\n".join(files) + "\n"


def check_hash(path: Path, want: str) -> None:
    got = hashlib.sha256(path.read_bytes()).hexdigest()
    if got != want:
        raise SystemExit(f"{path}: sha256 {got}, pinned {want}")


def prepare(cfg: dict, work: Path) -> dict:
    up = tomllib.loads((ROOT / "config/upstream.toml").read_text())
    src = ROOT / cfg["upstream_dir"]
    for key in (cfg["regs_source"], cfg["core_source"]):
        check_hash(src / key, up["rtl_sha256"][key])
    if work.exists():
        shutil.rmtree(work)
    (work / "rtl").mkdir(parents=True)
    bdma = (src / cfg["regs_source"]).read_text()
    first, last, regs = extract_module(bdma, cfg["regs_module"])
    (work / f"{cfg['regs_module']}.sv").write_text(
        f"// Cut from {cfg['regs_source']} lines {first}-{last} by tools/formal.py; not edited.\n" + regs)
    shutil.copy(src / cfg["core_source"], work / cfg["core_source"])
    # `patch` in a directory of our own: `git apply` inside this repository skips paths silently.
    subprocess.run(["patch", "-p1", "--forward", "--batch", "-s", "-i", str(ROOT / cfg["checker_patch"])],
                   cwd=work, check=True)
    for s in SPEC_SV:
        shutil.copy(ROOT / s, work / Path(s).name)
    bp = json.loads((ROOT / "spec/bio_params.json").read_text())
    params = core_params(bp["params"], localparam(bdma, cfg["mem_size_bytes_param"]))
    pred = json.loads((ROOT / cfg["classes"]).read_text())["formal_predicate"]
    ecfg = tomllib.loads((ROOT / "config/errata.toml").read_text())
    (work / cfg["errata_module"]).write_text(formal_predicate.sv_module(pred, ecfg))
    files = [Path(s).name for s in SPEC_SV] + [cfg["errata_module"], f"{cfg['regs_module']}.sv", cfg["core_source"]]
    (work / "bio.sby").write_text(sby_text(cfg, params, files))
    return {"regs_lines": [first, last], "params": params}


def image_tag(cfg: dict) -> str:
    im = cfg["image"]
    h = hashlib.sha256((ROOT / "formal/Dockerfile").read_bytes())
    for key in ("base_image", "oss_cad_suite_url", "oss_cad_suite_sha256"):
        h.update(im[key].encode())
    return f"{im['tag']}:{h.hexdigest()[:12]}"


def ensure_image(cfg: dict, tag: str) -> None:
    docker = cfg["docker"]
    if subprocess.run([docker, "image", "inspect", tag], capture_output=True).returncode == 0:
        return
    im = cfg["image"]
    cmd = shlex.split(os.environ.get("IMAGE_BUILD", "docker build")) + [
        "-t", tag,
        "--build-arg", f"BASE_IMAGE={im['base_image']}",
        "--build-arg", f"OSS_CAD_SUITE_URL={im['oss_cad_suite_url']}",
        "--build-arg", f"OSS_CAD_SUITE_SHA256={im['oss_cad_suite_sha256']}",
        str(ROOT / "formal"),
    ]
    subprocess.run(cmd, check=True)


def run_sby(cfg: dict, tag: str, work: Path, task: str) -> int:
    uid = f"{os.getuid()}:{os.getgid()}"
    cmd = [cfg["docker"], "run", "--rm", f"--cpus={cfg['cpus']}", "--network", "none", "--user", uid,
           "-e", "HOME=/w", "-v", f"{work}:/w", "-w", "/w", tag, "sby", "-f", "bio.sby", task]
    with open(work / f"{task}.out", "w") as out:
        return subprocess.run(cmd, stdout=out, stderr=subprocess.STDOUT, timeout=cfg["timeout_s"]).returncode


REACHED = "Reached cover statement"
UNREACHED = "Unreached cover statement"
STEP = re.compile(r"\bstep (\d+)")
TRACE = re.compile(r"Writing trace to VCD file: (\S+)")


def cover_label(loc: str, prefix: str = COVER_PREFIX) -> str | None:
    """The label in a log line or location (`picorv32: fb_quantum_c`) without the prefix."""
    m = re.search(rf"\b{prefix}(\w+)", loc)
    return m.group(1) if m else None


def parse_cover_log(text: str, prefix: str = COVER_PREFIX) -> tuple[dict[str, dict], list[str]]:
    """Map cover label -> {step, vcd} from the sby log; also return unreached labels.

    The engine prints "Reached cover statement in step N at picorv32: fb_x",
    then the VCD it writes for that step (one VCD may serve several covers).
    """
    reached, pending, unreached = {}, [], []
    for line in text.splitlines():
        if UNREACHED in line:
            if (lab := cover_label(line, prefix)) is not None:
                unreached.append(lab)
        elif REACHED in line and (m := STEP.search(line)):
            if (lab := cover_label(line, prefix)) is not None:
                pending.append((lab, int(m.group(1))))
        elif (m := TRACE.search(line)) and pending:
            for label, step in pending:
                reached.setdefault(label, {"step": step, "vcd": m.group(1)})
            pending = []
    return reached, sorted(set(unreached) - set(reached))


ELAPSED = re.compile(r"summary: Elapsed clock time \[H:MM:SS \(secs\)\]: \S+ \((\d+)\)")
FAILED = re.compile(r"failed assertion \S+?\.fb_(\w+) at \S+ step (\d+)")


def parse_summary(text: str) -> dict:
    """Wall time of an sby task and, for a failed bmc task, the assertion and step."""
    out = {}
    if m := ELAPSED.search(text):
        out["elapsed_s"] = int(m.group(1))
    if m := FAILED.search(text):
        out["failed"], out["step"] = m.group(1), int(m.group(2))
    return out


def parse_vcd(text: str, top: str, names: list[str]) -> list[dict[str, int | None]]:
    """Values of top-level signals `names` at each solver step (x/z -> None).

    smtbmc writes two timestamps per step (clock high, clock low); a step is
    the state at the even timestamps 0, 2h, 4h, ... where h is the first gap.
    """
    codes, scope, samples, cur, time = {}, [], [], {}, None
    for line in text.splitlines():
        parts = line.split()
        if not parts:
            continue
        if parts[0] == "$scope":
            scope.append(parts[2])
        elif parts[0] == "$upscope":
            scope.pop()
        elif parts[0] == "$var" and scope == [top] and parts[4] in names:
            codes.setdefault(parts[3], parts[4])
        elif parts[0].startswith("#"):
            if time is not None:
                samples.append((time, dict(cur)))
            time = int(parts[0][1:])
        elif parts[0][0] in "bB" and len(parts) == 2:
            if parts[1] in codes:
                v = parts[0][1:]
                cur[codes[parts[1]]] = None if re.search("[xXzZ]", v) else int(v, 2)
        elif parts[0][0] in "01xXzZ" and parts[0][1:] in codes:
            v = parts[0][0]
            cur[codes[parts[0][1:]]] = int(v) if v in "01" else None
    if time is not None:
        samples.append((time, dict(cur)))
    if len(samples) < 2:
        return [s for _, s in samples]
    period = 2 * samples[1][0]
    return [s for t, s in samples if t % period == 0]


def field_values(word: int, field: str) -> list[int]:
    rs1, rs2 = (word >> 15) & 31, (word >> 20) & 31
    shamt = ((word >> 12) & 1) << 5 | (word >> 2) & 31
    return {"rs1": [rs1], "rs2": [rs2], "c_shamt": [shamt], "any": [rs1, rs2]}[field]


def group_regs(group: str) -> set[int]:
    return {"fifo": set(bio_spec.FIFO_REGS), "quantum": {bio_spec.QUANTUM_REG},
            "event": {bio_spec.EVENT_WAIT_REG}}[group]


def check_witness(word: int, cover: dict) -> tuple[str, list[str]]:
    """Decode the witness word; return (mnemonic, problems) against the cover's class."""
    insn = bio_spec.decode(word)
    regs = group_regs(cover["group"])
    hits = [v for v in field_values(word, cover["field"]) if v in regs]
    touched = set(insn.reads) | (set(insn.writes) if cover["group"] == "quantum" else set())
    problems = [] if insn.legal or not cover.get("legal") else ["the cover asks for a legal word"]
    if not hits:
        problems.append(f"field {cover['field']} holds no {cover['group']} register")
    elif cover["expect"] == "unread" and any(h in touched for h in hits):
        problems.append(f"the word reads x{hits[0]}: not a phantom")
    elif cover["expect"] == "read" and not any(h in insn.reads for h in hits):
        problems.append(f"the word does not read x{hits[0]}")
    return insn.name, problems


def witnesses(cfg: dict, work: Path, log: str) -> dict:
    reached, unreached = parse_cover_log(log)
    top, names = cfg["core_module"], cfg["trace"]["signals"]
    out, problems = {}, []
    for label, cover in cfg["covers"].items():
        if label not in reached:
            out[label] = {"reached": False, **{k: cover[k] for k in ("mechanism", "doc")}}
            continue
        r = reached[label]
        rows = parse_vcd((work / "bio_find" / r["vcd"]).read_text(), top, names)[:r["step"] + 1]
        word = rows[-1].get("fb_insn") if rows else None
        name, probs = check_witness(word, cover) if word is not None else ("?", ["no fb_insn in trace"])
        problems += [f"{label}: {p}" for p in probs]
        length = 2 if word is not None and word & 3 != 3 else 4
        out[label] = {"reached": True, "mechanism": cover["mechanism"], "doc": cover["doc"],
                      "step": r["step"], "word": f"0x{word & ((1 << 8 * length) - 1):0{2 * length}x}"
                      if word is not None else None, "mnemonic": name, "trace": rows}
    return {"covers": out, "unreached": unreached, "problems": problems}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--prepare-only", action="store_true", help="write build/formal and stop")
    ap.add_argument("--task", choices=["find", "raw", "both", "crosscheck"], default="both")
    args = ap.parse_args(argv)
    cfg = load_cfg()
    work = ROOT / cfg["work_dir"]
    meta = prepare(cfg, work)
    if args.prepare_only:
        print(f"prepared {work}")
        return 0
    tag = image_tag(cfg)
    ensure_image(cfg, tag)
    if args.task == "crosscheck":
        import formal_cross
        return formal_cross.run(cfg, tag, work)
    result = {"generated_by": "make formal-find (tools/formal.py)", "image": cfg["image"]["oss_cad_suite_date"],
              "depth": cfg["find"]["depth"], "regs_lines": meta["regs_lines"]}
    rc = 0
    if args.task in ("raw", "both"):
        raw_rc = run_sby(cfg, tag, work, "raw")
        result["raw"] = {"depth": cfg["find"]["raw_depth"], "status": "FAIL as expected" if raw_rc == 0 else "unexpected",
                         **parse_summary((work / "raw.out").read_text())}
        rc |= raw_rc
    if args.task in ("find", "both"):
        find_rc = run_sby(cfg, tag, work, "find")
        log = (work / "find.out").read_text()
        result.update(witnesses(cfg, work, log))
        result["find_status"] = "PASS" if find_rc == 0 else f"exit {find_rc}"
        result["find_elapsed_s"] = parse_summary(log).get("elapsed_s")
        rc |= 1 if result["problems"] or result["unreached"] else 0
        (ROOT / cfg["witnesses"]).write_text(json.dumps(result, indent=1, sort_keys=True) + "\n")
    print(json.dumps({k: v for k, v in result.items() if k != "covers"}, sort_keys=True))
    return rc


if __name__ == "__main__":
    sys.exit(main())
