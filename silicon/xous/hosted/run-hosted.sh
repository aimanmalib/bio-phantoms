#!/usr/bin/env bash
# Builds bio-phantoms-hosted inside the xous-core tree pinned in config/upstream.toml
# and runs it under the kernel in hosted mode (ADR 0031), with the log server and
# the name server. Writes the console text to OUT_DIR/hosted-run.txt and the
# commit and toolchain to OUT_DIR/BUILD-INFO.txt; tools/xous_emu.py reads both.
# Needs git, cargo and network access. No board, no chip: the BIO block is the
# RTL table in src/fake.rs.
#
#   silicon/xous/hosted/run-hosted.sh OUT_DIR [WORK_DIR]
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
root=$(cd "$here/../../.." && pwd)
out=${1:?usage: run-hosted.sh OUT_DIR [WORK_DIR]}
work=${2:-$root/build/xous-hosted}
# The kernel's `cargo run` looks for the services under the tree's target/.
unset CARGO_TARGET_DIR
# The kernel at the pinned commit panics after the app ends; the run is judged by
# the result markers and the score line, not by this status. A run that has not
# printed them by now has hung.
run_timeout_s=${XOUS_HOSTED_TIMEOUT_S:-180}

field() { awk -v k="$1" '/^\[xous_core\]/{s=1;next} /^\[/{s=0} s && $1==k {gsub(/"/,"",$3); print $3}' "$root/config/upstream.toml"; }
repo=$(field repo)
commit=$(field commit)
[ -n "$repo" ] && [ -n "$commit" ] || { echo "no [xous_core] repo/commit in config/upstream.toml" >&2; exit 2; }

mkdir -p "$work" "$out"
out=$(cd "$out" && pwd)
tree="$work/xous-core"
if [ ! -d "$tree/.git" ]; then
  git clone -q --filter=blob:none --no-checkout "$repo" "$tree"
fi
git -C "$tree" fetch -q origin "$commit" 2>/dev/null || true
git -C "$tree" checkout -q --force "$commit"
[ "$(git -C "$tree" rev-parse HEAD)" = "$commit" ] || { echo "fetched tree is not $commit" >&2; exit 2; }

app="$tree/apps-dabao/bio-phantoms-check"
rm -rf "$app"
mkdir -p "$app/hosted"
cp -r "$root/silicon/xous/Cargo.toml" "$root/silicon/xous/plan.txt" "$root/silicon/xous/src" "$app/"
cp -r "$here/Cargo.toml" "$here/src" "$app/hosted/"
member='  "apps-dabao/bio-phantoms-check/hosted",'
grep -qF "$member" "$tree/Cargo.toml" || sed -i "s|^  \"apps-dabao/helloworld\",|&\n$member|" "$tree/Cargo.toml"
grep -qF "$member" "$tree/Cargo.toml" || { echo "could not add the app to the workspace" >&2; exit 2; }

cd "$tree"
t0=$(date +%s)
BIO_PHANTOMS_XOUS_COMMIT="$commit" cargo build --release --features hosted \
  -p xous-log -p xous-names -p bio-phantoms-hosted
(cd kernel && cargo build --release)
t1=$(date +%s)
bin="$tree/target/release"
set +e
(cd kernel && timeout "$run_timeout_s" cargo run -q --release -- \
  "$bin/xous-log" "$bin/xous-names" "$bin/bio-phantoms-hosted") > "$out/hosted-run.txt" 2>&1
status=$?
set -e
t2=$(date +%s)
{
  echo "xous-core $commit"
  rustc --version
  echo "build_s $((t1 - t0))"
  echo "run_s $((t2 - t1))"
  echo "kernel_exit $status"
} > "$out/BUILD-INFO.txt"
cat "$out/BUILD-INFO.txt"
grep -E '^(Score|Event register):' "$out/hosted-run.txt" || { echo "no score line in hosted-run.txt" >&2; exit 1; }
