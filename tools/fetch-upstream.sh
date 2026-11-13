#!/usr/bin/env bash
# Fetch the pinned upstream sources into build/upstream/<name> and check them.
#
# Reads config/upstream.toml: every table with `repo` and `commit` is fetched
# at exactly that commit (shallow; sparse when `paths` is given). The RTL files
# listed under [rtl_sha256] are then hashed in every source with `rtl_prefix`; any
# difference stops the script with a non-zero exit.
#
# Usage: tools/fetch-upstream.sh [name ...]   (default: every pinned source)
# Needs: git, python3 (3.11+), sha256sum, network access.
set -euo pipefail

root=$(cd "$(dirname "$0")/.." && pwd)
dest="$root/build/upstream"
cfg="$root/config/upstream.toml"
# Git variables from an outer hook would point git at the wrong repository.
unset GIT_DIR GIT_WORK_TREE GIT_INDEX_FILE

# One line per source: name<TAB>repo<TAB>commit<TAB>space-separated paths.
sources=$(python3 -I - "$cfg" "$@" <<'PY'
import sys, tomllib
cfg = tomllib.load(open(sys.argv[1], "rb"))
want = set(sys.argv[2:])
for name, t in cfg.items():
    if not (isinstance(t, dict) and "repo" in t and "commit" in t):
        continue
    if want and name not in want:
        continue
    paths = list(t.get("paths", []))
    if t.get("sparse"):
        if t.get("errata_doc"):
            paths.append(t["errata_doc"])
        paths += [t.get("rtl_prefix", "") + rel for rel in cfg["rtl_sha256"]]
    print("\t".join([name, t["repo"], t["commit"], " ".join(paths)]))
PY
)
[ -n "$sources" ] || { echo "fetch-upstream: no matching source in $cfg" >&2; exit 2; }

fetch() {  # name repo commit paths
  local dir="$dest/$1"
  if [ -d "$dir/.git" ] && [ "$(git -C "$dir" rev-parse HEAD 2>/dev/null)" = "$3" ]; then
    echo "fetch-upstream: $1 already at ${3:0:12}"
    return
  fi
  rm -rf "$dir"
  mkdir -p "$dir"
  git -C "$dir" init -q
  git -C "$dir" remote add origin "$2"
  if [ -n "$4" ]; then
    git -C "$dir" sparse-checkout set --no-cone $4
    git -C "$dir" fetch -q --depth 1 --filter=blob:none origin "$3"
  else
    git -C "$dir" fetch -q --depth 1 origin "$3"
  fi
  git -C "$dir" -c advice.detachedHead=false checkout -q FETCH_HEAD
  [ "$(git -C "$dir" rev-parse HEAD)" = "$3" ] || { echo "fetch-upstream: $1 is not at $3" >&2; exit 1; }
  echo "fetch-upstream: $1 at ${3:0:12}"
}

while IFS=$'\t' read -r name repo commit paths; do
  fetch "$name" "$repo" "$commit" "$paths"
done <<<"$sources"

# RTL hash check in every fetched source that carries the RTL (`rtl_prefix`).
python3 -I - "$cfg" "$dest" <<'PY'
import hashlib, sys, tomllib
from pathlib import Path
cfg = tomllib.load(open(sys.argv[1], "rb"))
dest = Path(sys.argv[2])
bad = 0
for name, t in cfg.items():
    if not (isinstance(t, dict) and "rtl_prefix" in t and (dest / name / ".git").is_dir()):
        continue
    for rel, want in cfg["rtl_sha256"].items():
        p = dest / name / (t["rtl_prefix"] + rel)
        got = hashlib.sha256(p.read_bytes()).hexdigest() if p.is_file() else "missing"
        if got != want:
            print(f"fetch-upstream: {name}/{rel}: sha256 {got}, pinned {want}", file=sys.stderr)
            bad = 1
        else:
            print(f"fetch-upstream: {name}/{rel}: sha256 ok")
sys.exit(bad)
PY
