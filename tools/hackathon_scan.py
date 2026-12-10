"""S1: the official and the patched post-link check over other public entries.

    python3 tools/hackathon_scan.py --scan    fetch the pinned commits (network), read and
                                              assemble their BIO programs, rewrite
                                              results/hackathon-scan.json and docs/HACKATHON-SCAN.md
    python3 tools/hackathon_scan.py           rewrite docs/HACKATHON-SCAN.md from the tracked result
    python3 tools/hackathon_scan.py --check   exit 1 when the document differs (no network, no container)

Settings: config/hackathon_scan.toml. The other repositories are data: their
Rust `bio_code!` programs are read with tools/rust_bio_code.py and their
assembly files line by line, then assembled with our toolchain in a container
without network (tools/upstream_scan.py `assemble`). Nothing of theirs is
built or run; C sources are listed only. The result keeps the bytes of every
instruction item, so the checks and the document can be redone from it alone.
A program whose bytes equal a program of the pinned upstream sources (scanned
in docs/UPSTREAM-SCAN.md) or an earlier program of the scan is counted once.
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import re
import subprocess
import sys
import tomllib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import rust_bio_code  # noqa: E402
import upstream_scan  # noqa: E402
from repro import ROOT  # noqa: E402

sys.path.insert(0, str(ROOT / "upstream"))
import patched as upstream_patched  # noqa: E402


# A directive that leaves the text section: .data/.bss/.rodata or .section with another name.
OTHER_SECTION = r'^\s*(\.(data|bss|rodata)\b|\.section\s+"?(?!\.text)[.\w])'

# A switch to a text section (.text, .text.main, ...): dropped, the program is
# assembled into .text as a whole so that the item offsets stay in one section.
TEXT_SECTION = r'^\s*(\.text\b|\.section\s+"?\.text)'


def load_cfg(root: Path = ROOT) -> dict:
    return tomllib.loads((root / "config/hackathon_scan.toml").read_text())


def load_checks(root: Path = ROOT) -> tuple:
    """(official, patched) bio_errata_check modules (pinned bio-sim, and with upstream/patches)."""
    ccfg = upstream_patched.load_cfg(root)
    path = root / ccfg["upstream_dir"] / "sw" / "bio_errata_check.py"
    if not path.exists():
        upstream_patched.apply(root, ccfg)
    spec = importlib.util.spec_from_file_location("bio_errata_check_official", path)
    official = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(official)
    return official, upstream_patched.load(root, ccfg)


# ---- reading the sources (scan mode) -------------------------------------------------------

def fetch(root: Path, cfg: dict) -> None:
    """Each repository at its pinned commit under clone_dir/<name> (network when missing)."""
    for repo in cfg["repos"]:
        d = root / cfg["clone_dir"] / repo["name"]
        git = ["git", "-C", str(d), "-c", "gc.auto=0"]
        env = upstream_patched.GIT_ENV
        head = subprocess.run(git + ["rev-parse", "HEAD"], capture_output=True, text=True, env=env).stdout.strip()
        if head == repo["commit"]:
            continue
        d.mkdir(parents=True, exist_ok=True)
        subprocess.run(["git", "init", "-q", str(d)], check=True, env=env)
        subprocess.run(git + ["fetch", "-q", "--depth", "1", repo["url"], repo["commit"]], check=True, env=env)
        subprocess.run(git + ["checkout", "-q", "--detach", "FETCH_HEAD"], check=True, env=env)


def strip_block_comments(text: str) -> str:
    """C block comments blanked out, newlines kept so line numbers stay."""
    return re.sub(r"/\*.*?\*/", lambda m: re.sub(r"[^\n]", " ", m.group(0)), text, flags=re.S)


def asm_program(rel: str, text: str, preprocessor: str) -> dict:
    """An assembly file as one program, one item per non-empty line, up to the
    first switch to a section other than text (what follows is not code)."""
    text = strip_block_comments(text)
    lines = text.splitlines()
    items = []
    for n, ln in enumerate(lines, 1):
        if re.match(OTHER_SECTION, ln):
            break
        if ln.strip() and not re.match(TEXT_SECTION, ln):
            items.append(rust_bio_code.Item(n, ln.strip()))
    pre = [ln.strip() for ln in lines if re.match(preprocessor, ln)]
    return {"kind": "asm", "file": rel, "line": 1, "name": Path(rel).name, "items": items, "header": 0,
            "unsupported": [f"needs the C preprocessor: {pre[0]}"] if pre else []}


def files(base: Path, globs: list[str], skip: list[str]) -> list[Path]:
    out = {p for g in globs for p in base.glob(g) if p.is_file() and ".git" not in p.relative_to(base).parts}
    return sorted(p for p in out if not any(str(p.relative_to(base)).startswith(s) for s in skip))


def collect_repo(base: Path, repo: dict, cfg: dict, macros: list[str], header: int) -> tuple[list, list]:
    """(programs, C source paths) of one checkout."""
    skip = repo.get("skip", [])
    progs = []
    named = re.compile(r"\b(" + "|".join(map(re.escape, macros)) + r")\s*!")
    for f in files(base, repo.get("rust", cfg["default_rust"]), skip):
        text, rel = f.read_text(errors="replace"), str(f.relative_to(base))
        if not named.search(text):
            continue
        try:
            found = rust_bio_code.programs(text, macros)
        except (IndexError, ValueError):
            progs.append({"kind": "rust", "file": rel, "line": 1, "name": "-", "items": [], "header": header,
                          "unsupported": ["the file could not be read as Rust (unterminated literal)"]})
            continue
        for p in found:
            progs.append({"kind": "rust", "file": rel, "line": p.line, "name": p.name,
                          "items": p.items, "header": header, "unsupported": p.unsupported})
    for f in files(base, repo.get("asm", cfg["default_asm"]), skip):
        prog = asm_program(str(f.relative_to(base)), f.read_text(errors="replace"), cfg["preprocessor"])
        if prog["file"] in repo.get("intermediate", []):
            prog["unsupported"] = [cfg["intermediate_reason"]]
        progs.append(prog)
    c = [str(f.relative_to(base)) for f in files(base, repo.get("c", cfg["default_c"]), skip)]
    for p in progs:    # assembler directives the repository builds with, as an item that has no bytes
        p["items"] = [rust_bio_code.Item(0, d) for d in repo.get("directives", [])] + p["items"]
    return progs, c


def unsupported_reason(p: dict) -> str:
    first = p["unsupported"][0]
    return first if p["kind"] == "asm" or not p["items"] and first.startswith("the file") \
        else f"item is not a string literal: {first}"


def item_bytes(items: list, image: bytes, syms: dict, relocs: set, directives: list[str]) -> list[list]:
    """[line, hex, holds an absolute address] for each instruction item with bytes."""
    out = []
    for k, item in enumerate(items):
        start = syms[upstream_scan.LABEL.format(k)]
        end = syms[upstream_scan.LABEL.format(k + 1)] if k + 1 < len(items) else syms[upstream_scan.END]
        if start == end or upstream_scan.is_data(item.text, directives):
            continue
        out.append([item.line, image[start:end].hex(), int(any(start <= r < end for r in relocs))])
    return out


def scan(root: Path = ROOT, cfg: dict | None = None) -> dict:
    cfg = cfg or load_cfg(root)
    ucfg = upstream_scan.load_cfg(root)
    fetch(root, cfg)
    upstream_scan.ensure_sources(root, ucfg)
    upstream = upstream_scan.collect(root, ucfg)
    repos = []
    for repo in cfg["repos"]:
        progs, c = collect_repo(root / cfg["clone_dir"] / repo["name"], repo, cfg, ucfg["macros"],
                                ucfg["header_bytes"])
        repos.append((repo, progs, c))
    jobs = [(f"u{i:03d}", p["items"], ucfg["header_bytes"]) for i, p in enumerate(upstream) if not p["unsupported"]]
    for r, (_repo, progs, _c) in enumerate(repos):
        jobs += [(f"r{r:02d}p{i:03d}", p["items"], p["header"]) for i, p in enumerate(progs) if not p["unsupported"]]
    work = root / cfg["work_dir"]
    tag = upstream_scan.assemble(root, ucfg, work, jobs)
    seen = {}
    for i, p in enumerate(upstream):
        image = upstream_scan.read_outputs(work, f"u{i:03d}")[0] if not p["unsupported"] else None
        if image is not None:
            seen.setdefault(hashlib.sha256(image[ucfg["header_bytes"]:]).hexdigest(),
                            f"upstream {p['source']} `{p['file']}` `{p['name']}`")
    official, patched = load_checks(root)
    out = []
    for r, (repo, progs, c) in enumerate(repos):
        rows = []
        for i, p in enumerate(progs):
            row = {k: p[k] for k in ("kind", "file", "line", "name")}
            image, syms, relocs, err = (upstream_scan.read_outputs(work, f"r{r:02d}p{i:03d}") if not p["unsupported"]
                                        else (None, {}, set(), unsupported_reason(p)))
            if image is None:
                row.update(status="not checked" if err == cfg["intermediate_reason"] else "not assembled",
                           reason=err)
                rows.append(row)
                continue
            digest = hashlib.sha256(image[p["header"]:]).hexdigest()
            items = item_bytes(p["items"], image, syms, relocs, ucfg["data_directives"])
            row.update(status="scanned", bytes=len(image) - p["header"], same_as=seen.get(digest),
                       writes_event_mask=upstream_scan.writes_reg(p["items"], ucfg["event_mask_names"]), items=items)
            seen.setdefault(digest, f"{repo['name']} `{p['file']}` `{p['name']}`")
            text = {it.line: " ".join(it.text.split()) for it in p["items"]}
            row["asm"] = {str(ln): text[ln] for ln, hx, _a in items if word_hits(bytes.fromhex(hx), official, patched)}
            rows.append(row)
        out.append({k: repo[k] for k in ("name", "url", "commit", "license")} | {"programs": rows, "c_sources": c})
    return {"assembler": {"mcpu": ucfg["assemble"]["mcpu"], "image": tag},
            "upstream": upstream_scan.pinned(root, ucfg), "repos": out}


# ---- checks and summary (both modes) ---------------------------------------------------------

def word_hits(code: bytes, official, patched) -> list[dict]:
    """Reported words of one item: offset, word, kinds of each check (a refused item gives one row)."""
    found = {}
    for name, mod in (("official", official), ("patched", patched)):
        try:
            issues = mod.scan_linked_code(code, len(code))
        except ValueError as e:
            return [{"off": 0, "word": code.hex(), "official": [], "patched": [f"refused: {e}"]}]
        for off, word, kind in issues:
            h = found.setdefault(off, {"off": off, "word": f"0x{word:0{4 if word & 3 != 3 else 8}x}",
                                       "official": [], "patched": []})
            h[name].append(kind)
    return [found[k] for k in sorted(found)]


def effect_keys(kinds: list[str]) -> list[str]:
    keys = []
    for k in kinds:
        key = k.split()[0] if k.startswith("BUG") else "fence" if k.startswith("fence") else k.split("-")[-1]
        if key not in keys:
            keys.append(key)
    return keys


def findings(result: dict, official, patched) -> list[dict]:
    """Every reported word of the distinct programs, with its effect and live or latent."""
    rows = []
    for repo in result["repos"]:
        for p in repo["programs"]:
            if p["status"] != "scanned" or p["same_as"]:
                continue
            for line, hx, absolute in p["items"]:
                for h in word_hits(bytes.fromhex(hx), official, patched):
                    refused = [k for k in h["patched"] if k.startswith("refused")]
                    keys = refused or effect_keys(h["patched"] + h["official"])
                    live = None if refused else any(k != "event" for k in keys) or p["writes_event_mask"]
                    rows.append({"repo": repo["name"], "file": p["file"], "program": p["name"], "line": line,
                                 "asm": p["asm"].get(str(line)), "word": h["word"], "official": h["official"],
                                 "patched": h["patched"], "effects": keys, "live": live,
                                 "absolute": bool(absolute)})
    return rows


def summary(repo: dict, hits: list[dict]) -> dict:
    progs = repo["programs"]
    scanned = [p for p in progs if p["status"] == "scanned"]
    distinct = [p for p in scanned if not p["same_as"]]
    mine = [h for h in hits if h["repo"] == repo["name"]]
    return {"found": len(progs), "not_checked": len(progs) - len(scanned),
            "upstream_copies": sum(1 for p in scanned if p["same_as"] and p["same_as"].startswith("upstream ")),
            "repeats": sum(1 for p in scanned if p["same_as"] and not p["same_as"].startswith("upstream ")),
            "distinct": len(distinct), "instructions": sum(len(p["items"]) for p in distinct),
            "official": sum(1 for h in mine if h["official"]), "patched": sum(1 for h in mine if h["patched"]),
            "live": sum(1 for h in mine if h["live"]), "latent": sum(1 for h in mine if h["live"] is False),
            "refused": sum(1 for h in mine if h["live"] is None),
            "c_sources": len(repo["c_sources"])}


def totals(result: dict, hits: list[dict]) -> dict:
    per = [summary(r, hits) for r in result["repos"]]
    return {k: sum(s[k] for s in per) for k in per[0]} | {"repos": len(per),
                                                         "with_programs": sum(1 for s in per if s["found"])}


# ---- document --------------------------------------------------------------------------------

def render(result: dict, hits: list[dict], cfg: dict, root: Path = ROOT) -> str:
    t = totals(result, hits)
    repo_rows = ["| Project | Commit | BIO programs found | Same as upstream | Repeated | Not checked"
                 " | Distinct programs scanned | Instruction items | Official check reports | Patched check reports"
                 " | Live | Latent | C sources (not built) |", "|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for r in result["repos"]:
        s = summary(r, hits)
        repo_rows.append(f"| {r['name']} | `{r['commit'][:12]}` | {s['found']} | {s['upstream_copies']} | {s['repeats']}"
                         f" | {s['not_checked']} | {s['distinct']} | {s['instructions']} | {s['official']}"
                         f" | {s['patched']} | {s['live']} | {s['latent']} | {s['c_sources']} |")
    if hits:
        hit_rows = ["| Project | File | Line | Program | Instruction | Word | Official check | Patched check"
                    " | Effect on the core | Live or latent |", "|---|---|---|---|---|---|---|---|---|---|"]
        for h in hits:
            eff = "; ".join(cfg["effects"].get(k, k) for k in h["effects"])
            hit_rows.append(f"| {h['repo']} | `{h['file']}` | {h['line']} | `{h['program']}` | `{h['asm']}`"
                            f" | `{h['word']}`{' (absolute address)' if h['absolute'] else ''}"
                            f" | {', '.join(h['official']) or '-'} | {', '.join(h['patched']) or '-'} | {eff}"
                            f" | {'-' if h['live'] is None else 'live' if h['live'] else 'latent'} |")
    else:
        hit_rows = ["None."]
    other = []
    for r in result["repos"]:
        for p in r["programs"]:
            note = (f"same bytes as {p['same_as']}" if p.get("same_as")
                    else f"{p['status']}: {p['reason']}" if p["status"] != "scanned" else None)
            if note:
                other.append(f"| {r['name']} | `{p['file']}` | {p['line']} | `{p['name']}` | {note} |")
    other = (["| Project | File | Line | Program | Why not counted |", "|---|---|---|---|---|"] + other) if other else ["None."]
    fields = {"repos": t["repos"], "with_programs": t["with_programs"], "found": t["found"],
              "distinct": t["distinct"], "instructions": t["instructions"], "official": t["official"],
              "patched": t["patched"], "live": t["live"], "latent": t["latent"],
              "mcpu": result["assembler"]["mcpu"],
              "upstream": ", ".join(f"{k} `{v[:12]}`" for k, v in result["upstream"].items()),
              "notes": "\n".join(f"- {n['repo']}: {n['text']}" for n in cfg.get("notes", [])) or "None.",
              "repo_table": "\n".join(repo_rows), "hit_table": "\n".join(hit_rows), "other_table": "\n".join(other)}
    return (root / "tools/templates/hackathon-scan.md").read_text().format(**fields)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--scan", action="store_true", help="fetch, assemble and rewrite the result too")
    ap.add_argument("--check", action="store_true", help="exit 1 when the document differs")
    args = ap.parse_args()
    cfg = load_cfg()
    res_path, doc_path = ROOT / cfg["result"], ROOT / cfg["doc"]
    if args.scan:
        res_path.write_text(json.dumps(scan(ROOT, cfg), indent=1) + "\n")
    result = json.loads(res_path.read_text())
    official, patched = load_checks(ROOT)
    hits = findings(result, official, patched)
    missing = [f"{h['repo']} {h['file']}:{h['line']}" for h in hits if h["asm"] is None]
    doc = render(result, hits, cfg)
    if args.check:
        stale = missing or not doc_path.exists() or doc_path.read_text() != doc
        if stale:
            print("hackathon-scan: stale " + (f"result (no text for {missing[0]})" if missing else cfg["doc"]),
                  file=sys.stderr)
        return 1 if stale else 0
    if missing:
        print(f"hackathon-scan: result has no text for {missing[0]}; run with --scan", file=sys.stderr)
        return 1
    doc_path.write_text(doc)
    print("hackathon-scan: " + json.dumps(totals(result, hits)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
