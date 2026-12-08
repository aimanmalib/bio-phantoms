#!/usr/bin/env bash
# Builds a Dabao developer image that runs bio-phantoms-board, at the xous-core
# commit pinned in config/upstream.toml, and copies the images and their SHA-256
# sums to OUT_DIR. Needs git, rustup and network access (the xous-core tree and
# the Xous Rust toolchain are fetched). See ../FLASH.md before using the image.
#
#   silicon/xous/board/build-image.sh OUT_DIR [WORK_DIR]
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
root=$(cd "$here/../../.." && pwd)
out=${1:?usage: build-image.sh OUT_DIR [WORK_DIR]}
work=${2:-$root/build/xous-image}
# The tree's xtask looks for its output under target/; a shared target dir breaks that.
unset CARGO_TARGET_DIR

field() { awk -v k="$1" '/^\[xous_core\]/{s=1;next} /^\[/{s=0} s && $1==k {gsub(/"/,"",$3); print $3}' "$root/config/upstream.toml"; }
repo=$(field repo)
commit=$(field commit)
[ -n "$repo" ] && [ -n "$commit" ] || { echo "no [xous_core] repo/commit in config/upstream.toml" >&2; exit 2; }

mkdir -p "$work" "$out"
tree="$work/xous-core"
# The image signer reads the Xous version from `git describe`, so the tree needs
# its history and tags; a blobless clone keeps that small.
if [ -d "$tree/.git" ] && [ "$(git -C "$tree" rev-parse --is-shallow-repository)" = true ]; then
  rm -rf "$tree"
fi
if [ ! -d "$tree/.git" ]; then
  git clone -q --filter=blob:none --no-checkout "$repo" "$tree"
fi
git -C "$tree" fetch -q --tags origin
git -C "$tree" checkout -q --force "$commit"
[ "$(git -C "$tree" rev-parse HEAD)" = "$commit" ] || { echo "fetched tree is not $commit" >&2; exit 2; }

# The app sits in apps-dabao/ like the tree's own Dabao apps; its library is the
# parent crate, so the board crate's relative paths reach the tree's libs/.
app="$tree/apps-dabao/bio-phantoms-check"
rm -rf "$app"
mkdir -p "$app"
cp -r "$root/silicon/xous/Cargo.toml" "$root/silicon/xous/plan.txt" "$root/silicon/xous/src" "$app/"
mkdir -p "$app/board"
cp -r "$here/Cargo.toml" "$here/src" "$app/board/"
member='  "apps-dabao/bio-phantoms-check/board",'
sed -i "s|^  \"apps-dabao/helloworld\",|&\n$member|" "$tree/Cargo.toml"
grep -qF "$member" "$tree/Cargo.toml" || { echo "could not add the app to the workspace" >&2; exit 2; }

cd "$tree"
rustup target add riscv32imac-unknown-none-elf >/dev/null
cargo xtask install-toolkit
build() { BIO_PHANTOMS_XOUS_COMMIT="$commit" cargo xtask dabao bio-phantoms-board --no-timestamp; }
if ! build; then
  # Newer cargo puts build-script output one folder deeper (build/<crate>/<hash>/out),
  # so utralib writes SVD_PATH under build/utralib/ instead of where xtask reads it.
  # Copy it to the place xtask expects and build again (the second pass is incremental).
  svd=target/riscv32imac-unknown-xous-elf/release/build/SVD_PATH
  alt=$(find target/riscv32imac-unknown-xous-elf/release/build -mindepth 2 -name SVD_PATH | head -1)
  { [ ! -f "$svd" ] && [ -n "$alt" ]; } || exit 1
  echo "copying $alt to $svd"
  cp "$alt" "$svd"
  build
fi

# The three UF2 files are what the board takes (loader, kernel and services, app).
for f in target/riscv32imac-unknown-xous-elf/release/loader.uf2 \
         target/riscv32imac-unknown-xous-elf/release/xous.uf2 \
         target/riscv32imac-unknown-xous-elf/release/apps.uf2; do
  [ -f "$f" ] || { echo "the build did not write $f" >&2; exit 1; }
  cp "$f" "$out/"
done
cd "$out"
sha256sum -- loader.uf2 xous.uf2 apps.uf2 > SHA256SUMS
echo "xous-core $commit" > BUILD-INFO.txt
rustc --version >> BUILD-INFO.txt
cat SHA256SUMS
