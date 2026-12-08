"""M5: run the patched post-link check over every BIO program upstream.

    python3 tools/upstream_scan.py           scan and rewrite results/upstream-scan.json
                                             and docs/UPSTREAM-SCAN.md
    python3 tools/upstream_scan.py --check   scan, exit 1 when either file differs

A BIO program is one `bio_code!`/`bio_code_aligned!` invocation in the pinned
sources (config/scan.toml; tools/rust_bio_code.py reads them). Each program is
assembled as its macro does (a 4-byte header word, then the items) in the
firmware toolchain container (no network), and every instruction item is
checked on its own bytes with the patched bio_errata_check (upstream/patches),
so data items and alignment never shift the decoding. Words that carry a
relocation (an absolute address) depend on where the program is linked; they
are checked with the address 0 and marked.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import tomllib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import demo_stuck  # noqa: E402
import rust_bio_code  # noqa: E402
from repro import ROOT  # noqa: E402

sys.path.insert(0, str(ROOT / "upstream"))
import patched as upstream_patched  # noqa: E402

LABEL = "__bio_scan_item_{}"
END = "__bio_scan_end"
SYM_RE = re.compile(r"^([0-9a-f]+)\s+\w\s+(__bio_scan_\w+)$")
REL_RE = re.compile(r"^([0-9a-f]+)\s+[0-9a-f]+\s+(R_RISCV_\w+)")


def load_cfg(root: Path = ROOT) -> dict:
    return tomllib.loads((root / "config/scan.toml").read_text())


def ensure_sources(root: Path, cfg: dict) -> None:
    """Fetch missing checkouts and add the sparse patterns the scan needs (network)."""
    for src in cfg["sources"]:
        d = root / src["dir"]
        if not (d / ".git").is_dir():
            subprocess.run(["bash", str(root / "tools/fetch-upstream.sh"), src["name"]], check=True)
        want = src.get("sparse_add", [])
        if want:
            have = subprocess.run(["git", "-C", str(d), "sparse-checkout", "list"], capture_output=True,
                                  text=True, env=upstream_patched.GIT_ENV).stdout.split()
            missing = [p for p in want if p not in have]
            if missing:
                subprocess.run(["git", "-C", str(d), "-c", "gc.auto=0", "sparse-checkout", "add", *missing],
                               check=True, env=upstream_patched.GIT_ENV)


def collect(root: Path, cfg: dict) -> list[dict]:
    """Every program in file order: source, path, macro, name, items, unsupported."""
    progs = []
    for src in cfg["sources"]:
        base = root / src["dir"]
        files = sorted({p for g in src["globs"] for p in base.glob(g) if ".git" not in p.parts})
        for f in files:
            for p in rust_bio_code.programs(f.read_text(errors="replace"), cfg["macros"]):
                progs.append({"source": src["name"], "file": str(f.relative_to(base)), "macro": p.macro,
                              "line": p.line, "name": p.name, "items": p.items, "unsupported": p.unsupported})
    return progs


def asm_text(items: list, header_bytes: int) -> str:
    """Assembly for one program: the macro's header word, a symbol before each item."""
    lines = ["    .section .text", "    .option norelax", f"    .zero {header_bytes}"]
    for k, item in enumerate(items):
        lines += [f"{LABEL.format(k)}:", item.text]
    lines += [f"{END}:", ""]
    return "\n".join(lines)


def container_script(names: list[str], cfg: dict) -> str:
    a = cfg["assemble"]
    pre = a["prefix"]
    out = ["set -u", "cd /w"]
    for n in names:
        out.append(f"python3 -m ziglang cc -target riscv32-freestanding -mcpu={a['mcpu']} -mno-relax -g0 -nostdlib"
                   f" -c -o {n}.o {n}.s 2> {n}.err"
                   f" && {pre}ld -m elf32lriscv --no-relax -Ttext=0 -e 0 -o {n}.elf {n}.o 2>> {n}.err"
                   f" && {pre}objcopy -O binary -j .text {n}.elf {n}.bin"
                   f" && {pre}nm {n}.o > {n}.sym && {pre}readelf -rW {n}.o > {n}.rel")
    return "\n".join(out) + "\n"


def is_data(text: str, directives: list[str]) -> bool:
    """True when the item has no instruction: only labels, comments, data directives."""
    for stmt in re.split(r"[\n;]", text):
        stmt = re.sub(r"#.*", "", stmt).strip()
        stmt = re.sub(r"^(\w+:\s*)+", "", stmt).strip()
        if stmt and stmt.split()[0] not in directives:
            return False
    return True


def writes_reg(items: list, names: list[str]) -> bool:
    """True when an instruction item has one of the register names as destination
    (first operand of anything but a store or a branch)."""
    for item in items:
        for stmt in re.split(r"[\n;]", item.text):
            stmt = re.sub(r"^(\w+:\s*)+", "", re.sub(r"#.*", "", stmt).strip())
            parts = stmt.split(None, 1)
            if len(parts) < 2 or re.match(r"^(s[bhwd]|c\.s[wd]|b\w*|c\.b\w*|j|c\.j|\.)", parts[0]):
                continue
            if parts[1].split(",")[0].strip() in names:
                return True
    return False


def check_program(mod, items: list, image: bytes, syms: dict[str, int], relocs: set[int],
                  header_bytes: int, directives: list[str]) -> tuple[int, list[dict]]:
    """(instruction items checked, hits) for one assembled program; pc from the loaded start."""
    checked, hits = 0, []
    for k, item in enumerate(items):
        start = syms[LABEL.format(k)]
        end = syms[LABEL.format(k + 1)] if k + 1 < len(items) else syms[END]
        if start == end or is_data(item.text, directives):
            continue
        checked += 1
        for off, word, kind in mod.scan_linked_code(image[start:end], end - start):
            pc = start + off
            hits.append({"line": item.line, "asm": " ".join(item.text.split()), "pc": pc - header_bytes,
                         "word": f"0x{word:0{4 if word < 0x10000 and word & 3 != 3 else 8}x}",
                         "kind": kind, "address_dependent": any(pc <= r < pc + 4 for r in relocs)})
    return checked, hits


def read_outputs(work: Path, n: str) -> tuple[bytes | None, dict, set, str]:
    if not (work / f"{n}.rel").exists():
        err = (work / f"{n}.err").read_text(errors="replace").strip().splitlines()
        first = next((ln for ln in err if "error" in ln), err[0] if err else "no output")
        return None, {}, set(), re.sub(r"^\S*\.s:", "", first).strip()
    syms = {}
    for ln in (work / f"{n}.sym").read_text().splitlines():
        m = SYM_RE.match(ln.strip())
        if m:
            syms[m.group(2)] = int(m.group(1), 16)
    relocs, in_text = set(), False
    for ln in (work / f"{n}.rel").read_text().splitlines():
        if ln.startswith("Relocation section"):
            in_text = "'.rela.text'" in ln
        elif in_text and (m := REL_RE.match(ln.strip())):
            relocs.add(int(m.group(1), 16))
    return (work / f"{n}.bin").read_bytes(), syms, relocs, ""


def assemble(root: Path, cfg: dict, work: Path, jobs: list[tuple[str, list, int]]) -> str:
    """Assemble each job (name, items, header bytes) in the toolchain container
    without network into work/<name>.{bin,sym,rel,err}; returns the image tag."""
    a = cfg["assemble"]
    work.mkdir(parents=True, exist_ok=True)
    for old in work.glob("*.*"):
        old.unlink()
    for name, items, header in jobs:
        (work / f"{name}.s").write_text(asm_text(items, header))
    (work / "scan.sh").write_text(container_script([j[0] for j in jobs], cfg))
    demo_cfg = tomllib.loads((root / a["toolchain_config"]).read_text())
    tag = demo_stuck.toolchain_tag(demo_cfg)
    demo_stuck.ensure_toolchain(demo_cfg, tag, os.environ.get("IMAGE_BUILD", "docker build"))
    subprocess.run([a["docker"], "run", "--rm", f"--cpus={a['cpus']}", "--network", "none",
                    "--user", f"{os.getuid()}:{os.getgid()}", "-e", "HOME=/w/home", "-v", f"{work}:/w",
                    "--entrypoint", "sh", tag, "/w/scan.sh"], check=True, timeout=a["container_timeout_s"])
    return tag


def scan(root: Path = ROOT, cfg: dict | None = None) -> dict:
    cfg = cfg or load_cfg(root)
    a = cfg["assemble"]
    ensure_sources(root, cfg)
    progs = collect(root, cfg)
    work = root / a["work_dir"]
    tag = assemble(root, cfg, work, [(f"p{i:03d}", p["items"], cfg["header_bytes"])
                                     for i, p in enumerate(progs) if not p["unsupported"]])
    mod = upstream_patched.load(root)
    out = []
    for i, p in enumerate(progs):
        row = {k: p[k] for k in ("source", "file", "line", "macro", "name")}
        row["items"] = len(p["items"])
        if p["unsupported"]:
            row.update(status="not assembled", reason=f"item is not a string literal: {p['unsupported'][0]}")
        else:
            image, syms, relocs, err = read_outputs(work, f"p{i:03d}")
            if image is None:
                row.update(status="not assembled", reason=err)
            else:
                checked, hits = check_program(mod, p["items"], image, syms, relocs, cfg["header_bytes"],
                                              cfg["data_directives"])
                row.update(status="scanned", instructions=checked, bytes=len(image) - cfg["header_bytes"],
                           relocated=len(relocs),
                           writes_event_mask=writes_reg(p["items"], cfg["event_mask_names"]), hits=hits)
        out.append(row)
    return {"commits": pinned(root, cfg), "assembler": {"mcpu": a["mcpu"], "image": tag}, "programs": out,
            "notes": cfg.get("notes", [])}


def pinned(root: Path, cfg: dict) -> dict:
    up = tomllib.loads((root / "config/upstream.toml").read_text())
    return {s["name"]: up[s["name"]]["commit"] for s in cfg["sources"]}


def summary(result: dict) -> dict:
    progs = result["programs"]
    scanned = [p for p in progs if p["status"] == "scanned"]
    hits = [h for p in scanned for h in p["hits"]]
    return {"programs": len(progs), "scanned": len(scanned), "not_assembled": len(progs) - len(scanned),
            "instructions": sum(p["instructions"] for p in scanned),
            "programs_hit": sum(1 for p in scanned if p["hits"]), "hits": len(hits),
            "relocated": sum(p["relocated"] for p in scanned),
            "relocated_programs": sum(1 for p in scanned if p["relocated"]),
            "address_dependent": sum(h["address_dependent"] for h in hits)}


def render(result: dict) -> str:
    s = summary(result)
    c = result["commits"]
    rows = ["# Upstream scan (M5)", "",
            "Generated by `make upstream-scan` (`tools/upstream_scan.py`, settings `config/scan.toml`); do not edit.", "",
            "The patched post-link check (`upstream/patches`) run over every `bio_code!` and `bio_code_aligned!`",
            "program in the pinned sources: "
            + ", ".join(f"{k} `{v[:12]}`" for k, v in c.items()) + ".",
            f"Each program is assembled as its macro does (`{result['assembler']['mcpu']}`, linker relaxation off)",
            "and each instruction item is checked on its own bytes; data items are skipped.", "",
            f"- Programs found: {s['programs']}; assembled and scanned: {s['scanned']}; not assembled: {s['not_assembled']}.",
            f"- Instruction items checked: {s['instructions']}.",
            f"- Programs with a reported word: {s['programs_hit']}; reported words: {s['hits']}"
            f" (of these, {s['address_dependent']} hold an absolute address).",
            f"- Instruction words that hold an absolute address (relocations): {s['relocated']} in"
            f" {s['relocated_programs']} programs. They are checked as linked at address 0; their value in the"
            " shipped firmware depends on where it is linked.", ""]
    hits = [(p, h) for p in result["programs"] if p["status"] == "scanned" for h in p["hits"]]
    rows += ["## Reported words", ""]
    if not hits:
        rows += [f"None found in {s['scanned']} programs.", ""]
    else:
        rows += ["| File | Line | Program | Instruction | Word | Check reports | Absolute address"
                 " | Program writes the event mask (x27) |", "|---|---|---|---|---|---|---|---|"]
        for p, h in hits:
            rows.append(f"| `{p['source']}/{p['file']}` | {h['line']} | `{p['name']}` | `{h['asm']}` | `{h['word']}`"
                        f" | `{h['kind']}` | {'yes' if h['address_dependent'] else 'no'}"
                        f" | {'yes' if p['writes_event_mask'] else 'no'} |")
        rows += ["", "A field of 30 waits for an event only while the event mask (x27) is not 0"
                 " (`docs/ERRATA-MAP.md`). The last column says whether the program writes x27 at all, not which"
                 " value; the host can also leave a mask from an earlier program.", ""]
        notes = [f"- `{n['file']}` `{n['program']}`: {n['text']}" for n in result.get("notes", [])]
        if notes:
            rows += ["Read from the sources by hand (`config/scan.toml` `[[notes]]`):", "", *notes, ""]
    rows += ["## Programs", "", "| File | Line | Program | Macro | Status | Instruction items | Reported |",
             "|---|---|---|---|---|---|---|"]
    for p in result["programs"]:
        status = p["status"] if p["status"] == "scanned" else f"not assembled: {p['reason']}"
        rows.append(f"| `{p['source']}/{p['file']}` | {p['line']} | `{p['name']}` | `{p['macro']}` | {status}"
                    f" | {p.get('instructions', '-')} | {len(p.get('hits', [])) if p['status'] == 'scanned' else '-'} |")
    return "\n".join(rows) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--check", action="store_true", help="exit 1 when the tracked files differ")
    args = ap.parse_args()
    cfg = load_cfg()
    result = scan(ROOT, cfg)
    files = {ROOT / cfg["result"]: json.dumps(result, indent=1) + "\n", ROOT / cfg["doc"]: render(result)}
    stale = [str(f.relative_to(ROOT)) for f, text in files.items() if not f.exists() or f.read_text() != text]
    if args.check:
        if stale:
            print("upstream-scan: stale " + ", ".join(stale), file=sys.stderr)
        return 1 if stale else 0
    for f, text in files.items():
        f.write_text(text)
    print("upstream-scan: " + json.dumps(summary(result)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
