#!/bin/sh
# Build the two public-key engine models (ADR 0036) and run every command file.
# Run from a bundle folder made by `tools/pke_spike.py bundle`: rtl/ holds the
# fetched RTL, h/ this harness, cmds-*.txt the scenarios. Results go to $OUT
# (default: out/), one out-NAME.txt per cmds-NAME.txt.
set -eu
B=$(pwd)
OUT=${OUT:-$B/out}
mkdir -p "$OUT"
FLAGS="$(cat "$B/h/flags.txt") --cc --exe --build -j 2 -Icommon/rtl -Icrypto_top/rtl -Iamba/rtl"
verilator --version > "$OUT/verilator.txt"
build() {  # top-module wrapper driver
  cd "$B/rtl/rtl/modules"
  # shellcheck disable=SC2086
  verilator $FLAGS --top-module "$1" -Mdir "$B/obj_$1" "$B/h/pke_models.sv" -f "$B/h/files.f" \
    "$B/h/$2" "$B/h/$3" > "$B/build-$1.log" 2>&1 || { grep -m8 -B2 -E "error|Error" "$B/build-$1.log"; exit 1; }
  cd "$B"
}
build pke_top pke_top.sv pke_main.cpp
build pke_core_top pke_core_top.sv pke_core_main.cpp
for f in cmds-*.txt; do
  name=${f#cmds-}
  case "$name" in
    core*) "$B/obj_pke_core_top/Vpke_core_top" < "$f" > "$OUT/out-$name" ;;
    *) "$B/obj_pke_top/Vpke_top" < "$f" > "$OUT/out-$name" ;;
  esac
done
