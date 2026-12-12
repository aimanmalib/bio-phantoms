// Line-driven Verilator driver for the Keccak core of the hash engine
// (hashcore_sha3.sv, top module, ADR 0039). This file models what sits around
// the core in the chip: a RAM with a registered read and one more register
// stage (ramrdat, ramrdatreg) and the five 64-bit lane registers (vreg) that
// take vregpre when vregwr is set. RAM areas follow the core's default
// parameters: state A at 0, pi buffer B at 25, tables P0 at 50 and P1 at 55.
// Commands on stdin, one per line; replies on stdout:
//   reset                   -> ok
//   table I HEX64           -> ok      (word I of the 29 parameter words, P0 then P1)
//   perm MAX L0 .. L24      -> done|timeout CYCLES L0 .. L24 (lanes in hex, index x + 5y)
#include "Vhashcore_sha3.h"
#include "verilated.h"
#include <cstdint>
#include <cstdio>
#include <iostream>
#include <sstream>
#include <string>

static Vhashcore_sha3* top;
static uint64_t ram[79];
static uint64_t vreg[5];
static uint64_t rdat, rdatreg;

// vreg is `[0:4][63:0]`: element J sits at bits (4 - J) * 64 .. + 63.
static void put_vreg() {
  for (int j = 0; j < 5; j++) {
    top->vreg[2 * (4 - j)] = (uint32_t)vreg[j];
    top->vreg[2 * (4 - j) + 1] = (uint32_t)(vreg[j] >> 32);
  }
  top->ramrdat = rdat;
  top->ramrdatreg = rdatreg;
}

static uint64_t pre(int j) {
  return ((uint64_t)top->vregpre[2 * (4 - j) + 1] << 32) | top->vregpre[2 * (4 - j)];
}

// One clock: sample the core's outputs before the edge, clock the core, then
// update the RAM and registers around it as nonblocking writes would.
static void cycle() {
  top->clk = 0;
  put_vreg();
  top->eval();
  unsigned addr = (top->rambase + top->ramptr) % 79;
  bool wr = top->ramwr;
  uint64_t wdat = top->ramwdat;
  uint64_t next_vreg[5];
  for (int j = 0; j < 5; j++) next_vreg[j] = (top->vregwr >> (4 - j)) & 1 ? pre(j) : vreg[j];
  uint64_t next_rdat = ram[addr];
  top->clk = 1;
  top->eval();
  if (wr) ram[addr] = wdat;
  rdatreg = rdat;
  rdat = next_rdat;
  for (int j = 0; j < 5; j++) vreg[j] = next_vreg[j];
  put_vreg();
  top->eval();
}

int main(int argc, char** argv) {
  Verilated::commandArgs(argc, argv);
  top = new Vhashcore_sha3;
  top->ce = 1;
  std::string line;
  while (std::getline(std::cin, line)) {
    std::istringstream in(line);
    std::string cmd;
    in >> cmd;
    if (cmd == "reset") {
      top->resetn = 0; top->start = 0;
      for (int i = 0; i < 4; i++) cycle();
      top->resetn = 1;
      for (int i = 0; i < 4; i++) cycle();
      puts("ok");
    } else if (cmd == "table") {
      unsigned i; std::string h;
      in >> i >> h;
      ram[50 + i] = std::stoull(h, nullptr, 16);
      puts("ok");
    } else if (cmd == "perm") {
      unsigned long max; in >> max;
      for (int i = 0; i < 25; i++) { std::string h; in >> h; ram[i] = std::stoull(h, nullptr, 16); }
      top->start = 1; cycle(); top->start = 0;
      unsigned long n = 1;
      bool done = false;
      while (n < max && !done) { done = top->done; if (!done) { cycle(); n++; } }
      printf("%s %lu", done ? "done" : "timeout", n);
      for (int i = 0; i < 25; i++) printf(" %016llx", (unsigned long long)ram[i]);
      puts("");
    } else {
      puts("?");
    }
    fflush(stdout);
  }
  top->final();
  delete top;
  return 0;
}
