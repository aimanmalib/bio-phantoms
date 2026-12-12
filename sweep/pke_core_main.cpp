// Line-driven Verilator driver for sweep/pke_core_top.sv.in (the public-key
// compute core). Commands on stdin, one per line; replies on stdout:
//   reset                         -> ok
//   w SEL ADDR HEX64              -> ok          (backdoor RAM write)
//   r SEL ADDR                    -> HEX64       (backdoor RAM read)
//   run IR NLEN ELEN N0HEX MAX    -> done|timeout CYCLES QREGHEX
// IR, NLEN, ELEN and MAX are decimal; N0HEX is up to 64 hex digits.
#include "Vpke_core_top.h"
#include "verilated.h"
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <iostream>
#include <sstream>
#include <string>

static Vpke_core_top* top;
static void tick() { top->clk = 0; top->eval(); top->clk = 1; top->eval(); }

static void set_wide(VlWide<8>& w, const std::string& hex) {
  std::string h = std::string(64 - std::min<size_t>(64, hex.size()), '0') + hex.substr(hex.size() > 64 ? hex.size() - 64 : 0);
  for (int i = 0; i < 8; i++) w[i] = (uint32_t)std::stoul(h.substr(64 - 8 * (i + 1), 8), nullptr, 16);
}

static std::string get_wide(const VlWide<8>& w) {
  char buf[65];
  for (int i = 0; i < 8; i++) snprintf(buf + 8 * i, 9, "%08x", (unsigned)w[7 - i]);
  return std::string(buf, 64);
}

int main(int argc, char** argv) {
  Verilated::commandArgs(argc, argv);
  top = new Vpke_core_top;
  std::string line;
  while (std::getline(std::cin, line)) {
    std::istringstream in(line);
    std::string cmd;
    in >> cmd;
    if (cmd == "reset") {
      top->resetn = 0; top->start = 0; top->bd_we = 0;
      for (int i = 0; i < 4; i++) tick();
      top->resetn = 1;
      for (int i = 0; i < 4; i++) tick();
      std::cout << "ok" << std::endl;
    } else if (cmd == "w") {
      unsigned sel, addr; std::string hex;
      in >> sel >> addr >> hex;
      top->bd_sel = sel; top->bd_addr = addr; top->bd_wdata = std::stoull(hex, nullptr, 16); top->bd_we = 1;
      tick();
      top->bd_we = 0; top->eval();
      std::cout << "ok" << std::endl;
    } else if (cmd == "r") {
      unsigned sel, addr;
      in >> sel >> addr;
      top->bd_sel = sel; top->bd_addr = addr; top->eval();
      char buf[17]; snprintf(buf, sizeof buf, "%016llx", (unsigned long long)top->bd_rdata);
      std::cout << buf << std::endl;
    } else if (cmd == "run") {
      unsigned ir, nlen, elen; unsigned long max; std::string n0;
      in >> ir >> nlen >> elen >> n0 >> max;
      top->ir = ir; top->nlen = nlen; top->elen = elen; set_wide(top->n0, n0);
      top->start = 1; tick(); top->start = 0;
      unsigned long c = 1; bool done = false;
      while (c < max) { tick(); c++; if (top->done) { done = true; break; } }
      // Let the core return to idle: a start during its END state would be lost.
      for (int i = 0; i < 4; i++) tick();
      std::cout << (done ? "done " : "timeout ") << c << " " << get_wide(top->qreg) << std::endl;
    } else if (!cmd.empty()) {
      std::cout << "error unknown command" << std::endl;
    }
  }
  top->final();
  delete top;
  return 0;
}
