#!/usr/bin/env python3
"""Run instruction words through the BIO RTL and classify what each one does.

The driver sweep/sweep_main.cpp is built once (Verilator, inside the pinned
bio-sim image, against the RTL in that image) and then runs many cases in one
process. For every case the program is

    setup ; mask_on|mask_off ; fill_own per own sentinel ; stamp ; W ; stamp ; spin

where `stamp` pushes the core's cycle count (x31) to FIFO0. The verdict uses
only what a host reads over APB: the two stamps, the sentinels left in each
FIFO, the trap bit and whether a write to sfr_event_set releases a stuck
core. The probe columns (`wb_*`) must agree with that verdict, otherwise the
case is `mismatch_unexplained`. Settings: config/sweep.toml.

Usage:
    tools/sweep.py check                       the known cases must give their class
    tools/sweep.py run SPACE CTX [--limit N]   sweep a space in one context;
                                               resumes from build/sweep/<space>-<ctx>.csv
    tools/sweep.py summary SPACE CTX           class counts of the cases done so far
    tools/sweep.py tidy [--apply]              list (or, with --apply, remove) old driver builds
                                               and compress the raw files of finished sweeps
"""
from __future__ import annotations

import argparse
import csv
import gzip
import hashlib
import io
import os
import shutil
import subprocess
import sys
import time
import tomllib
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "spec"))
sys.path.insert(0, str(ROOT / "tools"))
from bio_spec import Ctx, decode, effects  # noqa: E402
from repro import ensure_image  # noqa: E402
import sweep_retain  # noqa: E402

FIFOS = 4
EXTRA = ("word", "length", "ctx", "class", "detail")


def load_cfg() -> dict:
    return tomllib.loads((ROOT / "config/sweep.toml").read_text())


def image() -> str:
    return tomllib.loads((ROOT / "config/upstream.toml").read_text())["bio_sim"]["image"]


def length(word: int) -> int:
    return 4 if word & 3 == 3 else 2


def layout(mask: bool, cfg: dict) -> list[int]:
    """The words before W: setup, the mask word, the own-FIFO sentinels, the first stamp."""
    p = cfg["program"]
    # fill_own names x16; the core's own FIFO k is x(16 + k).
    fill = p["fill_own"] + (cfg["sim"]["core"] << 7)
    return [p["setup"], p["mask_on"] if mask else p["mask_off"],
            *[fill | v << 20 for v in own_sentinels(cfg)], p["stamp"]]


def own_sentinels(cfg: dict) -> list[int]:
    own = cfg["sim"]["sentinels"][cfg["sim"]["core"]]
    if any(not 0 <= v < 0x800 for v in own):
        raise ValueError("config/sweep.toml: the own FIFO sentinels must fit an addi immediate")
    return own


def prefill(cfg: dict) -> int:
    n = {len(v) for v in cfg["sim"]["sentinels"]}
    if len(n) != 1 or len(cfg["sim"]["sentinels"]) != FIFOS:
        raise ValueError("config/sweep.toml: one sentinel list per FIFO, all the same length")
    return n.pop()


def prefix(cfg: dict) -> list[int]:
    """Halfwords run between the first stamp and W (`program.prefix`, empty by default)."""
    return list(cfg["program"].get("prefix", []))


def slot(cfg: dict) -> int:
    """Bytes between the first stamp and the second: W and its pad, with the prefix when there is one."""
    return 4 if not prefix(cfg) else 8


def w_pc(cfg: dict) -> int:
    """Byte address of W."""
    return 4 * len(layout(False, cfg)) + 2 * len(prefix(cfg))


def spin_pc(cfg: dict) -> int:
    """Byte address of the final jump: the slot and the second stamp follow the layout."""
    return 4 * len(layout(False, cfg)) + slot(cfg) + 4


def program(word: int, mask: bool, cfg: dict) -> list[int]:
    """The 32-bit memory words of one case (see the module docstring).

    The slot holds the prefix, W, then `pad16` halfwords up to its size."""
    p = cfg["program"]
    halves = prefix(cfg) + ([word & 0xFFFF, word >> 16] if length(word) == 4 else [word])
    halves += [p["pad16"]] * (slot(cfg) // 2 - len(halves))
    if len(halves) * 2 != slot(cfg):
        raise ValueError("config: the prefix and W do not fit the slot")
    packed = [halves[i] | halves[i + 1] << 16 for i in range(0, len(halves), 2)]
    return layout(mask, cfg) + packed + [p["stamp"], p["spin"]]


def space_words(name: str, cfg: dict):
    """Instruction words of a sweep space, in a fixed order."""
    sp = cfg["space"][name]
    if sp["kind"] == "all16":
        yield from (h for h in range(1 << 16) if h & 3 != 3)
    elif sp["kind"] == "struct32":
        # `field`: keep only words whose [19:15] or [24:20] field has this value.
        keep = (lambda a, b: True) if "field" not in sp else (lambda a, b: sp["field"] in (a, b))
        for op in range(32):
            for f3 in range(8):
                for f7 in sp["funct7"]:
                    for rs1 in range(32):
                        for rs2 in range(32):
                            if keep(rs1, rs2):
                                yield (f7 << 25) | (rs2 << 20) | (rs1 << 15) | (f3 << 12) | (sp["rd"] << 7) | (op << 2) | 3
    elif sp["kind"] == "rd32":
        for base in sp["bases"]:
            yield from (base | (rd << 7) for rd in range(32))
    else:
        raise ValueError(f"unknown space kind {sp['kind']}")


def case_id(word: int, ctx: str) -> str:
    return f"{ctx}-{word:0{2 * length(word)}x}"


def controls(cfg: dict) -> list[int]:
    return [cfg["program"]["control32"], cfg["program"]["control16"]]


# ---------------------------------------------------------------- building

def build_dir(cfg: dict) -> Path:
    """The build directory in work_dir, named by a hash of everything the driver depends on."""
    b = cfg["build"]
    h = hashlib.sha256(image().encode())
    for part in (b["flags"], b["cflags"], b["top"]):
        h.update(repr(part).encode())
    for src in b["sources"] + b.get("headers", []):
        h.update((ROOT / src).read_bytes())
    return ROOT / cfg["work_dir"] / f"obj-{h.hexdigest()[:12]}"


def build(cfg: dict) -> Path:
    """Build the driver (cached in work_dir, see build_dir)."""
    b = cfg["build"]
    obj = build_dir(cfg)
    work = obj.parent
    exe = obj / "sweep_sim"
    if exe.exists():
        retain(cfg, work, obj)
        return exe
    obj.mkdir(parents=True, exist_ok=True)
    srcs = " ".join(f"/src/{s}" for s in b["sources"])
    script = (f"verilator {' '.join(b['flags'])} --top-module {b['top']} -f rtl.f {srcs} "
              f"--CFLAGS '{b['cflags']}' -Mdir /obj -o sweep_sim > /obj/build.log 2>&1")
    ensure_image(cfg["docker"], image())
    t0 = time.monotonic()
    r = subprocess.run(docker(cfg, obj) + ["-w", up_rtl_dir(), "--entrypoint", "sh", image(), "-c", script],
                       timeout=cfg["build_timeout_s"])
    if r.returncode != 0 or not exe.exists():
        print("\n".join((obj / "build.log").read_text().splitlines()[-20:]), file=sys.stderr)
        raise SystemExit(f"sweep: driver build failed (exit {r.returncode})")
    print(f"sweep: driver built in {time.monotonic() - t0:.1f} s ({obj.name})")
    retain(cfg, work, obj)
    return exe


def retain(cfg: dict, work: Path, current: Path) -> None:
    """Mark `current` as the build in use and remove the old builds ([retain] keep_builds)."""
    os.utime(current)
    for p in sweep_retain.prune_builds(work, current, sweep_retain.retain_cfg(cfg)["keep_builds"]):
        print(f"sweep: removed old driver build {p.name}")


def up_rtl_dir() -> str:
    return tomllib.loads((ROOT / "config/upstream.toml").read_text())["bio_sim"]["image_rtl_dir"]


def docker(cfg: dict, obj: Path) -> list[str]:
    return [cfg["docker"], "run", "--rm", "-i", f"--cpus={cfg['cpus']}", "--network", "none",
            "--user", f"{os.getuid()}:{os.getgid()}", "-v", f"{ROOT}:/src:ro", "-v", f"{obj}:/obj"]


def params(cfg: dict) -> list[str]:
    s = cfg["sim"]
    keys = ("fclk_mhz", "core", "reset_pclk", "run_cycles", "release_cycles", "settle_cycles",
            "event_release", "trace_cycles")
    out = [f"param {k} {int(s[k]) if isinstance(s[k], bool) else s[k]}" for k in keys if k in s]
    out += [f"param restart {int(s['restart'])}", f"param fresh_model {int(s['fresh_model'])}",
            f"param spin_pc {spin_pc(cfg)}"]
    out.append(f"param prefill {prefill(cfg)}")
    out += [f"param sentinel{k}_{i} {v:#x}" for k, lst in enumerate(s["sentinels"]) for i, v in enumerate(lst)]
    return out


def simulate(cfg: dict, cases: list[tuple[str, int, str]], sink, budget: float | None = None,
             trace=None) -> int:
    """Run (id, word, ctx) cases in one container; `sink(header, row)` gets each raw row.

    `trace(fields)` gets the trace lines (`sim.trace_cycles`). Stops feeding new
    cases after `budget` seconds. Returns the number run."""
    exe = build(cfg)
    proc = subprocess.Popen(docker(cfg, exe.parent) + ["--entrypoint", "/obj/sweep_sim", image()],
                            stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, bufsize=1)
    proc.stdin.write("\n".join(params(cfg)) + "\n")
    header = proc.stdout.readline().rstrip("\n").split(",")
    t0, done = time.monotonic(), 0
    try:
        for cid, word, ctx in cases:
            if budget is not None and time.monotonic() - t0 > budget:
                break
            c = cfg["contexts"][ctx]
            words = program(word, c["mask"], cfg)
            proc.stdin.write(f"case {cid} {cfg['sim']['sfr_config']:#x} {c['qdiv']:#x} {len(words)} "
                             + " ".join(f"{w:#x}" for w in words) + "\n")
            proc.stdin.flush()
            while True:  # skip anything the RTL prints ($display) before the row
                line = proc.stdout.readline()
                if not line:
                    raise SystemExit(f"sweep: driver stopped at case {cid}")
                if line.startswith(cid + ","):
                    break
                if trace and line.startswith("trace,"):
                    trace(line.rstrip("\n").split(",")[1:])
            sink(header, line.rstrip("\n").split(","))
            done += 1
    finally:
        proc.stdin.close()
        proc.wait(timeout=60)
    return done


# ---------------------------------------------------------------- verdict

@dataclass
class Obs:
    pops: list[int]
    pushes: list[int]
    delta: int | None      # T1 - T0 in cycles, when both stamps arrived
    done: bool
    released: int          # -1 not needed, 0 still stuck, 1 freed by sfr_event_set
    trap: bool
    pc: int


def observe(r: dict, cfg: dict) -> Obs:
    s = cfg["sim"]
    pops, pushes, delta = [], [], None
    for k in range(FIFOS):
        items = [int(x, 16) for x in r[f"fifo{k}"].split(":") if x]
        sent, lead = s["sentinels"][k], len(s["sentinels"][k])
        while lead and items[:lead] != sent[-lead:]:  # the unpopped tail of the sentinels
            lead -= 1
        pops.append(len(sent) - lead)
        rest = items[lead:]
        if k == 0:  # T0 first, T1 last when the program finished
            stamps = (1 if rest else 0) + (1 if r["done"] == "1" and len(rest) > 1 else 0)
            if stamps == 2:
                delta = (rest[-1] - rest[0]) & 0x3FFFFFFF
            pushes.append(len(rest) - stamps)
        else:
            pushes.append(len(rest))
    return Obs(pops, pushes, delta, r["done"] == "1", int(r["released"]), r["trap"] == "1", int(r["pc"]))


def classify(r: dict, word: int, mask: bool, baseline: dict[int, int], cfg: dict) -> tuple[str, str]:
    """(class, detail) of one raw row against the specification."""
    o = observe(r, cfg)
    eff = effects(decode(word), Ctx(event_mask=1 if mask else 0, events=0))
    wb = {k: int(v) for k, v in r.items() if k.startswith("wb_")}
    bad: list[str] = []      # disagreements: the case is unexplained
    found: list[str] = []    # effects beyond the specification
    notes: list[str] = []
    for k in range(FIFOS):
        want_pop, want_push = int(k in eff.pops), int(k in eff.pushes)
        if o.pops[k] > want_pop:
            found.append(f"phantom_fifo({k})")
        elif o.pops[k] < want_pop:
            bad.append(f"fifo{k}: {o.pops[k]} pops, spec {want_pop}")
        if o.pushes[k] != want_push:
            bad.append(f"fifo{k}: {o.pushes[k]} pushes, spec {want_push}")
        if wb[f"wb_rd{k}"] != o.pops[k]:
            bad.append(f"fifo{k}: probe saw {wb[f'wb_rd{k}']} reads, host {o.pops[k]} pops")
    if o.trap != eff.trap:
        bad.append("trap observed" if o.trap else "no trap")
    if o.trap:  # effects before the trap still count (fifo above)
        found.insert(0, "trap")
        return ("mismatch_unexplained", "; ".join(bad)) if bad else ("+".join(found), "")
    late = None if o.delta is None else o.delta - baseline[length(word)]
    if o.done and o.released == -1 and late is not None and late > cfg["verdict"]["late_threshold"]:
        if wb["wb_qhalt"] == 0:
            bad.append(f"late {late} without a quantum halt")
        elif not eff.quantum_halt:
            found.append(f"phantom_quantum(late {late})")
    elif o.released == 1:
        if wb["wb_evwait"] == 0:
            bad.append("released by an event without an event wait")
        elif not eff.event_wait:
            found.append("phantom_event")
    elif not o.done:
        if wb["wb_evwait"] > 0:  # in this RTL model sfr_event_set does not end the wait
            notes.append("event wait not released by sfr_event_set")
            if not eff.event_wait:
                found.append("phantom_event")
        elif wb["wb_qhalt"] > 0:
            if not eff.quantum_halt:
                found.append("phantom_quantum(permanent)")
        elif o.pc != w_pc(cfg):
            found.append("wander")
        else:
            bad.append(f"stuck at pc {o.pc}")
    if bad:
        return "mismatch_unexplained", "; ".join(bad)
    return ("+".join(found) if found else "ok"), "; ".join(notes)


def base_names(cls: str) -> set[str]:
    return {part.split("(")[0] for part in cls.split("+")}


def baselines(rows: dict[str, dict], ctx: str, cfg: dict) -> dict[int, int]:
    out = {}
    for w in controls(cfg):
        o = observe(rows[case_id(w, ctx)], cfg)
        if o.delta is None:
            raise SystemExit(f"sweep: control {w:#x} did not finish in {ctx}")
        out[length(w)] = o.delta
    return out


# ---------------------------------------------------------------- commands

def check(cfg: dict) -> int:
    ctxs = sorted({c["ctx"] for c in cfg["check"]})
    cases = [(case_id(w, x), w, x) for x in ctxs for w in controls(cfg)]
    cases += [(case_id(c["word"], c["ctx"]), c["word"], c["ctx"]) for c in cfg["check"]]
    rows: dict[str, dict] = {}
    t0 = time.monotonic()
    n = simulate(cfg, cases, lambda h, v: rows.__setitem__(v[0], dict(zip(h, v))))
    wall = time.monotonic() - t0
    fails = 0
    for c in cfg["check"]:
        ctx = c["ctx"]
        cls, detail = classify(rows[case_id(c["word"], ctx)], c["word"], cfg["contexts"][ctx]["mask"],
                               baselines(rows, ctx, cfg), cfg)
        ok = base_names(cls) == {c["class"]}
        fails += not ok
        print(f"  {'ok  ' if ok else 'FAIL'} {c['word']:#010x} {ctx}: {cls} {detail}".rstrip())
    print(f"sweep-check: {n} cases, {len(cfg['check']) - fails}/{len(cfg['check'])} classes as expected; "
          f"{wall:.1f} s including the container")
    return 1 if fails else 0


def read_part(part: Path) -> tuple[list[str] | None, dict[str, list[str]]]:
    """(header, complete rows by id) of a partial run file, or of its .csv.gz once compressed
    (docs/decisions/0014); empty when neither exists."""
    f = sweep_retain.open_part(part)
    if f is None:
        return None, {}
    with f:
        return sweep_retain.read_rows(f)


def run_part(cfg: dict, part: Path, todo: list[tuple[str, int, str]], budget: float | None = None):
    """Run the cases of `todo` not yet in `part` (--resume) and append them to it.

    Returns (cases run, wall seconds, header, rows by id)."""
    part.parent.mkdir(parents=True, exist_ok=True)
    header, rows = read_part(part)
    todo = [t for t in todo if t[0] not in rows]
    if not todo:
        return 0, 0.0, header, rows
    with part.open("w", newline="") as f:
        out = csv.writer(f)
        if header:
            out.writerow(header)
            out.writerows(rows.values())

        def sink(h, v):
            nonlocal header
            if header is None:
                header = h
                out.writerow(h)
            out.writerow(v)
            f.flush()
            rows[v[0]] = v
        t0 = time.monotonic()
        n = simulate(cfg, todo, sink, budget=budget)
    return n, time.monotonic() - t0, header, rows


def run(cfg: dict, space: str, ctx: str, limit: int | None) -> int:
    part = ROOT / cfg["work_dir"] / f"{space}-{ctx}.csv"
    words = controls(cfg) + [w for w in space_words(space, cfg) if w not in controls(cfg)]
    _h, done = read_part(part)
    todo = [(case_id(w, ctx), w, ctx) for w in words if case_id(w, ctx) not in done]
    if limit is not None:
        todo = todo[:limit]
    n, wall, header, rows = run_part(cfg, part, todo, budget=cfg["chunk_seconds"])
    left = sum(1 for w in words if case_id(w, ctx) not in rows)
    rate = f" ({n / wall:.1f} cases/s)" if n and wall else ""
    print(f"sweep: {space}/{ctx}: ran {n} cases in {wall:.1f} s{rate}; {len(rows)} done, {left} left")
    if rows:
        report(classified(cfg, ctx, words, header, rows), cfg["report_list_max"])
    if left == 0:
        finish(cfg, space, ctx, words, header, rows)
        compress(cfg, part)
    return 0


def compress(cfg: dict, part: Path) -> None:
    """Compress the raw file of a finished sweep ([retain] compress_finished, docs/decisions/0014)."""
    result = sweep_retain.result_of(part, ROOT / cfg["results_dir"])
    if sweep_retain.compress_finished(cfg) and sweep_retain.finished(part, result):
        print(f"sweep: compressed {sweep_retain.compress_part(part).relative_to(ROOT)}")


def classified(cfg: dict, ctx: str, words: list[int], header: list[str], rows: dict) -> list[tuple]:
    """(word, raw row, class, detail) for every word that has a row, in sweep order."""
    named = {k: dict(zip(header, v)) for k, v in rows.items()}
    base = baselines(named, ctx, cfg)
    mask = cfg["contexts"][ctx]["mask"]
    out = []
    for w in words:
        cid = case_id(w, ctx)
        if cid in rows:
            out.append((w, rows[cid], *classify(named[cid], w, mask, base, cfg)))
    return out


def tally(cases: list[tuple]) -> dict[str, int]:
    """Count cases per class name set (parameters in parentheses dropped)."""
    counts: dict[str, int] = {}
    for _w, _row, cls, _detail in cases:
        key = "+".join(sorted(base_names(cls)))
        counts[key] = counts.get(key, 0) + 1
    return dict(sorted(counts.items(), key=lambda kv: (-kv[1], kv[0])))


def report(cases: list[tuple], list_max: int) -> None:
    """Print class counts and the first `list_max` unexplained words (all are in the CSV)."""
    print(f"sweep: classes over {len(cases)} cases")
    for name, k in tally(cases).items():
        print(f"  {k:7d} {name}")
    odd = [w for w, _row, cls, _d in cases if base_names(cls) == {"mismatch_unexplained"}]
    if odd:
        more = f" ... and {len(odd) - list_max} more" if len(odd) > list_max else ""
        print("  mismatch_unexplained: " + " ".join(f"{w:#x}" for w in odd[:list_max]) + more)


def summary(cfg: dict, space: str, ctx: str) -> int:
    part = ROOT / cfg["work_dir"] / f"{space}-{ctx}.csv"
    header, rows = read_part(part)
    if header is None:
        raise SystemExit(f"sweep: no {part.relative_to(ROOT)}; run `tools/sweep.py run {space} {ctx}` first")
    words = controls(cfg) + [w for w in space_words(space, cfg) if w not in controls(cfg)]
    report(classified(cfg, ctx, words, header, rows), cfg["report_list_max"])
    return 0


def finish(cfg: dict, space: str, ctx: str, words: list[int], header: list[str], rows: dict) -> None:
    """Write results/sweep-<space>-<ctx>.csv.gz with the class of every case (deterministic)."""
    buf = io.StringIO()
    out = csv.writer(buf, lineterminator="\n")
    out.writerow(list(header) + list(EXTRA))
    for w, row, cls, detail in classified(cfg, ctx, words, header, rows):
        out.writerow(row + [f"{w:#x}", length(w), ctx, cls, detail])
    dest = ROOT / cfg["results_dir"] / f"sweep-{space}-{ctx}.csv.gz"
    dest.parent.mkdir(parents=True, exist_ok=True)
    with dest.open("wb") as raw, gzip.GzipFile(fileobj=raw, mode="wb", mtime=0, filename="") as gz:
        gz.write(buf.getvalue().encode())
    print(f"sweep: wrote {dest.relative_to(ROOT)}")


def result_classes(cfg: dict, space: str, ctx: str) -> dict[int, str]:
    """word -> class from results/sweep-<space>-<ctx>.csv.gz."""
    path = ROOT / cfg["results_dir"] / f"sweep-{space}-{ctx}.csv.gz"
    with gzip.open(path, "rt", newline="") as f:
        return {int(r["word"], 16): r["class"] for r in csv.DictReader(f)}


def compare(cfg: dict, space: str, ctx_a: str, ctx_b: str) -> int:
    """Print how two finished contexts of a space differ (docs/decisions/0005)."""
    a, b = result_classes(cfg, space, ctx_a), result_classes(cfg, space, ctx_b)
    hit = {k: {w for w, c in m.items() if "phantom" in c} for k, m in ((ctx_a, a), (ctx_b, b))}
    diff = [w for w in a if a[w] != b.get(w)]
    x30 = [w for w in diff if 30 in fields(w)]
    rest = [w for w in diff if w not in x30]
    print(f"sweep: {space}: {ctx_a} vs {ctx_b}: {len(diff)} words differ in class, {len(x30)} with x30 in a register field")
    print(f"  phantom words: {len(hit[ctx_a])} vs {len(hit[ctx_b])}, {len(hit[ctx_a] & hit[ctx_b])} in both")
    for k, n in tally([(w, None, f"{a[w]}>{b.get(w)}", "") for w in rest]).items():
        print(f"  {n:7d} other words {k}")
    return 0


def tidy(cfg: dict, apply: bool) -> int:
    """List what retention would remove or compress in work_dir; do it with `apply` (docs/decisions/0014)."""
    work = ROOT / cfg["work_dir"]
    keep = sweep_retain.retain_cfg(cfg)["keep_builds"]
    current = build_dir(cfg)
    if not current.exists():  # not built yet: keep the newest builds instead
        found = sweep_retain.builds(work)
        current = found[0] if found else current
    stale = sweep_retain.stale_builds(work, current, keep)
    parts = sweep_retain.compressible(work, ROOT / cfg["results_dir"]) if sweep_retain.compress_finished(cfg) else []
    mb = lambda n: f"{n / 1e6:.1f} MB"  # noqa: E731
    verb = "" if apply else "would "
    print(f"sweep: tidy {work.relative_to(ROOT)} (keep_builds = {keep}, current {current.name})")
    freed = 0
    for p in stale:
        n = sweep_retain.size(p)
        freed += n
        print(f"  {verb}remove {p.name} ({mb(n)})")
        if apply:
            shutil.rmtree(p)
    for p in parts:
        raw = p.stat().st_size
        freed += raw - sweep_retain.compress_part(p).stat().st_size if apply else raw
        print(f"  {verb}compress {p.name} ({mb(raw)} raw)")
    for p in sweep_retain.unmanaged(work):
        print(f"  left alone {p.name} ({mb(sweep_retain.size(p))})")
    note = "" if apply else " at most (compressed files take some space); run with --apply to do it"
    print(f"sweep: {verb}free {mb(freed)}{note}")
    return 0


def fields(word: int) -> tuple[int, ...]:
    """Register fields of a word: rd/rs1/rs2 for 32-bit, the 5-bit fields [11:7] and [6:2] for 16-bit."""
    if length(word) == 4:
        return (word >> 7) & 31, (word >> 15) & 31, (word >> 20) & 31
    return (word >> 7) & 31, (word >> 2) & 31


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("check")
    r = sub.add_parser("run")
    r.add_argument("space")
    r.add_argument("ctx")
    r.add_argument("--limit", type=int)
    sm = sub.add_parser("summary")
    sm.add_argument("space")
    sm.add_argument("ctx")
    cp = sub.add_parser("compare")
    cp.add_argument("space")
    cp.add_argument("ctx", nargs=2)
    td = sub.add_parser("tidy")
    td.add_argument("--apply", action="store_true", help="remove and compress (default: only list)")
    args = ap.parse_args(argv)
    cfg = load_cfg()
    if args.cmd == "tidy":
        return tidy(cfg, args.apply)
    if args.cmd == "check":
        return check(cfg)
    if args.cmd == "compare":
        return compare(cfg, args.space, *args.ctx)
    if args.space not in cfg["space"] or args.ctx not in cfg["contexts"]:
        ap.error(f"space in {sorted(cfg['space'])}, context in {sorted(cfg['contexts'])}")
    allowed = cfg["space"][args.space].get("contexts")
    if allowed is not None and args.ctx not in allowed:
        ap.error(f"space {args.space} runs in {allowed} only (config/sweep.toml)")
    if args.cmd == "summary":
        return summary(cfg, args.space, args.ctx)
    return run(cfg, args.space, args.ctx, args.limit)


if __name__ == "__main__":
    sys.exit(main())
