// Line-driven Verilator driver for sweep/pke_top.sv.in (the whole public-key
// engine: control FSM, DMA channels and compute core). The driver plays the
// APB master and the SCE RAM segments the engine reads and writes. Time runs
// in steps; the bus clock has a period of 4 steps and the engine clock a
// period set by `clk` (0 = stopped). Commands on stdin, replies on stdout:
//   reset                    -> ok
//   clk PKEPERIOD PKEEN      -> ok      (engine clock period in steps; clkpkeen)
//   apbw ADDR VALUE          -> ok      (hex)
//   apbr ADDR                -> VALUE   (hex)
//   mem ADDR VALUE           -> ok      (one 32-bit SCE RAM word, hex)
//   dump ADDR N              -> N words (hex)
//   run FUNC MAX             -> done|timeout CYCLES rd RD wr WR trace STATE@CYCLE ...
//                               (FUNC hex; MAX and CYCLES in bus clock cycles;
//                               RD/WR = first SCE RAM word read/written, hex, -1 none)
//   wait MAX                 -> as run, without starting: wait for the engine to go idle
#include "Vpke_top.h"
#include "verilated.h"
#include <cstdio>
#include <iostream>
#include <map>
#include <sstream>
#include <string>

static Vpke_top* top;
static std::map<uint32_t, uint32_t> mem;
static unsigned long t = 0, pke_period = 4;
static long first_rd = -1, first_wr = -1;
static const unsigned BUS_PERIOD = 4;

// Advance one step; returns true on a bus clock rising edge.
static bool step() {
  uint32_t rd_addr = top->rp_addr; bool rd = top->rp_rd;
  uint32_t wr_addr = top->wp_addr, wr_dat = top->wp_wdat; bool wr = top->wp_wr;
  t++;
  bool clk = (t % BUS_PERIOD) < BUS_PERIOD / 2;
  bool rise = clk && !top->clk;
  top->clk = clk; top->clksce = clk;
  top->clkpke = pke_period ? ((t % pke_period) < pke_period / 2) : 0;
  top->eval();
  if (rise) {
    if (wr) { mem[wr_addr] = wr_dat; if (first_wr < 0) first_wr = wr_addr; }
    if (rd && first_rd < 0) first_rd = rd_addr;
    if (rd) { top->rp_rdat = mem.count(rd_addr) ? mem[rd_addr] : 0; top->eval(); }
  }
  return rise;
}
static void cycle() { while (!step()) {} }

static void apb(bool write, uint32_t addr, uint32_t data, uint32_t* rdata) {
  top->psel = 1; top->pwrite = write; top->paddr = addr; top->pwdata = data; top->penable = 0;
  cycle();
  top->penable = 1; top->eval();
  if (rdata) *rdata = top->prdata;
  cycle();
  top->psel = 0; top->penable = 0; top->pwrite = 0; top->eval();
}

int main(int argc, char** argv) {
  Verilated::commandArgs(argc, argv);
  top = new Vpke_top;
  top->rp_vld = 1; top->clkpkeen = 1;
  std::string line;
  while (std::getline(std::cin, line)) {
    std::istringstream in(line);
    std::string cmd; in >> cmd;
    if (cmd == "reset") {
      top->resetn = 0;
      for (int i = 0; i < 8; i++) cycle();
      top->resetn = 1;
      for (int i = 0; i < 8; i++) cycle();
      std::cout << "ok" << std::endl;
    } else if (cmd == "clk") {
      unsigned en; in >> pke_period >> en; top->clkpkeen = en;
      std::cout << "ok" << std::endl;
    } else if (cmd == "apbw" || cmd == "apbr" || cmd == "mem" || cmd == "dump") {
      std::string a, b; in >> a >> b;
      uint32_t addr = std::stoul(a, nullptr, 16);
      if (cmd == "apbw") { apb(true, addr, std::stoul(b, nullptr, 16), nullptr); std::cout << "ok" << std::endl; }
      else if (cmd == "apbr") { uint32_t v; apb(false, addr, 0, &v); printf("%08x\n", v); fflush(stdout); }
      else if (cmd == "mem") { mem[addr] = std::stoul(b, nullptr, 16); std::cout << "ok" << std::endl; }
      else { unsigned n = std::stoul(b); for (unsigned i = 0; i < n; i++) printf("%08x%s", mem.count(addr + i) ? mem[addr + i] : 0, i + 1 < n ? " " : "\n"); fflush(stdout); }
    } else if (cmd == "run" || cmd == "wait") {
      std::string f; unsigned long max;
      if (cmd == "run") {
        in >> f >> max;
        apb(true, 0x00, std::stoul(f, nullptr, 16), nullptr);
        apb(true, 0x04, 0x5a, nullptr);
      } else {
        in >> max;
      }
      std::ostringstream tr; first_rd = first_wr = -1;
      unsigned last = 0xffff; unsigned long c = 0; bool left = (cmd == "wait"), done = false;
      while (c < max) {
        if (top->mfsm != last) { last = top->mfsm; tr << " " << std::hex << last << std::dec << "@" << c; }
        if (top->mfsm != 0) left = true;
        if (left && top->mfsm == 0) { done = true; break; }
        cycle(); c++;
      }
      std::cout << (done ? "done " : "timeout ") << c << " rd " << std::hex << first_rd << " wr " << first_wr << std::dec << " trace" << tr.str() << std::endl;
    } else if (!cmd.empty()) {
      std::cout << "error unknown command" << std::endl;
    }
  }
  top->final();
  delete top;
  return 0;
}
