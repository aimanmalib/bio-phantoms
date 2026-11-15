// sweep_main: batch driver for the BIO phantom-register sweep.
//
// The clocking model and the APB transactor follow bio-sim's harness
// (sim/sim_main.cpp in https://github.com/baochip/bio-sim, Apache-2.0,
// Copyright the bio-sim authors). This file is not that harness: it runs many
// cases in one process and prints one CSV row per case.
//
// Input (stdin), one line each:
//   param <name> <value>                          simulator settings (first)
//   case <id> <sfr_config> <qdiv> <nwords> <w0> ... <wn-1>
// All numbers accept 0x prefixes. For every case the driver:
//   starts from a new model when fresh_model is set (power-on state; see
//   run_case), resets the block; writes the program words that differ from what is known
//   to be in core memory (and restores words the previous case's core wrote);
//   prefills each FIFO with its sentinels (not the core's own when the restart
//   bit is used: the restart clears it, so the program fills it); writes sfr_config and the quantum
//   divider; starts the core; runs until the PC settles on spin_pc, the core
//   traps, or run_cycles pass; if not finished, writes sfr_event_set and runs
//   release_cycles more; then reads sfr_dbg, sfr_flevel and drains every FIFO.
// Output (stdout): a header, then one row per case; see COLUMNS below.
// With `param trace_cycles N` (N > 0) the driver also prints, before the row,
// one line per fclk cycle for the first N cycles of the run:
//   trace,<id>,<cycle>,<pc>,<quanta_halt>,<penable>,<quantum>,<stall>,<mem_valid>,<mem_ready>,<mem_la_read>
// (bits of the case's core). It is the waveform used to explain a verdict.
// The columns up to `fifo3` are what a host can read over APB (the verdict);
// the `wb_` columns count probe cycles during the run (the explanation).

#include "Vbio_bdma_wrapper.h"
#include "Vbio_bdma_wrapper___024root.h"
#include "verilated.h"

#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <iostream>
#include <map>
#include <set>
#include <sstream>
#include <stdexcept>
#include <string>
#include <vector>

#define PROBE(sig) (dut->rootp->bio_bdma_wrapper__DOT__bio_bdma__DOT__##sig)

static const char* COLUMNS =
    "id,cycles,done,released,trap,pc,lvl0,lvl1,lvl2,lvl3,fifo0,fifo1,fifo2,fifo3,"
    "wb_rd0,wb_rd1,wb_rd2,wb_rd3,wb_wr0,wb_wr1,wb_wr2,wb_wr3,"
    "wb_qhalt,wb_evwait,wb_stall,wb_ramwr,wb_events";

// APB offsets on the main port (bio-sim's SFR table).
enum : uint32_t {
    SFR_CTRL = 0x00, SFR_CONFIG = 0x08, SFR_FLEVEL = 0x0C, SFR_TXF0 = 0x10,
    SFR_RXF0 = 0x20, SFR_EVENT_SET = 0x38, SFR_QDIV0 = 0x50, SFR_DBG0 = 0x90,
};
static const int FIFOS = 4;
static const int MEM_WORDS = 1024;

static uint64_t num(const std::string& s) { return std::stoull(s, nullptr, 0); }

struct Params {
    double fclk_mhz = 700.0;
    int core = 0, reset_pclk = 16, settle_cycles = 4, prefill = 2, restart = 0, fresh_model = 0;
    uint64_t trace_cycles = 0;
    uint64_t run_cycles = 3000, release_cycles = 3000;
    uint32_t spin_pc = 0, event_release = 0xFFFFFF;
    static const int MAX_FILL = 8;
    uint32_t sentinel[FIFOS][MAX_FILL] = {};

    void set(const std::string& k, const std::string& v) {
        if (k == "fclk_mhz") fclk_mhz = std::stod(v);
        else if (k == "core") core = (int)num(v);
        else if (k == "reset_pclk") reset_pclk = (int)num(v);
        else if (k == "settle_cycles") settle_cycles = (int)num(v);
        else if (k == "prefill") {
            prefill = (int)num(v);
            if (prefill < 0 || prefill > MAX_FILL) throw std::runtime_error("bad prefill");
        }
        else if (k == "restart") restart = (int)num(v);
        else if (k == "fresh_model") fresh_model = (int)num(v);
        else if (k == "run_cycles") run_cycles = num(v);
        else if (k == "release_cycles") release_cycles = num(v);
        else if (k == "trace_cycles") trace_cycles = num(v);
        else if (k == "spin_pc") spin_pc = (uint32_t)num(v);
        else if (k == "event_release") event_release = (uint32_t)num(v);
        else if (k.rfind("sentinel", 0) == 0) {  // sentinel<fifo>_<slot>
            int f = std::stoi(k.substr(8)), i = std::stoi(k.substr(k.find('_') + 1));
            if (f < 0 || f >= FIFOS || i < 0 || i >= MAX_FILL) throw std::runtime_error("bad " + k);
            sentinel[f][i] = (uint32_t)num(v);
        }
        else throw std::runtime_error("unknown param " + k);
    }
};

struct Bus {  // one APB slave port of the wrapper
    CData *psel, *penable, *pwrite, *apbactive, *pstrb, *pprot, *pready;
    SData *paddr;
    IData *pwdata, *prdata;
};
#define BUS(PFX) Bus{&dut->PFX##PSEL, &dut->PFX##PENABLE, &dut->PFX##PWRITE, &dut->PFX##APBACTIVE, \
                     &dut->PFX##PSTRB, &dut->PFX##PPROT, &dut->PFX##PREADY, \
                     &dut->PFX##PADDR, &dut->PFX##PWDATA, &dut->PFX##PRDATA}

struct Counts { uint64_t rd[FIFOS] = {}, wr[FIFOS] = {}, qhalt = 0, evwait = 0, stall = 0, ramwr = 0; };

class Sweep {
public:
    explicit Sweep(VerilatedContext* ctx, const Params& p) : p_(p), ctx_(ctx) { build(); }
    ~Sweep() { dut->final(); delete dut; }

    std::string run_case(const std::string& id, uint32_t config, uint32_t qdiv,
                         const std::vector<uint32_t>& words) {
        // Some core state has no reset (the decoded register addresses), so a
        // case can leave the core halted on a phantom x20 read across the block
        // reset; a new model starts every case from the same power-on state.
        if (p_.fresh_model && cases_ > 0) { dut->final(); delete dut; build(); }
        ++cases_;
        id_ = id;
        return run_one(id, config, qdiv, words);
    }

private:
    void build() {
        dut = new Vbio_bdma_wrapper{ctx_};
        pclk_div_ = (p_.fclk_mhz >= 700.0) ? 16 : 8;  // as bio-sim
        sfr_ = BUS();
        imem_[0] = BUS(IM0_); imem_[1] = BUS(IM1_); imem_[2] = BUS(IM2_); imem_[3] = BUS(IM3_);
        for (Bus* b : {&sfr_, &imem_[0], &imem_[1], &imem_[2], &imem_[3]}) idle(*b);
        Bus fp[4] = {BUS(FP0_), BUS(FP1_), BUS(FP2_), BUS(FP3_)};
        for (Bus& b : fp) idle(b);
        dut->aw_ready = 1; dut->ar_ready = 1; dut->w_ready = 1;
        dut->r_valid = 0; dut->r_data = 0; dut->r_resp = 0; dut->r_last = 0;
        dut->r_id = 0; dut->r_user = 0; dut->b_valid = 0; dut->b_resp = 0;
        dut->b_id = 0; dut->b_user = 0; dut->hrdata = 0; dut->hready = 1;
        dut->hresp = 0; dut->hruser = 0; dut->hreadym = 1;
        dut->cmatpg = 0; dut->cmbist = 0; dut->sramtrm = 0;
        dut->fclk = 0; dut->pclk = 0; dut->hclk = 0; dut->resetn = 0; dut->gpio_in = 0;
        half_ = 0;
        known_.assign(MEM_WORDS, 0);   // core memory starts at zero in the model
        unknown_.clear();
    }

    std::string run_one(const std::string& id, uint32_t config, uint32_t qdiv,
                        const std::vector<uint32_t>& words) {
        reset();
        Bus& im = imem_[p_.core];
        for (int a = 0; a < MEM_WORDS; ++a) {
            uint32_t want = a < (int)words.size() ? words[a] : 0;
            if (unknown_.count(a) || known_[a] != want) { write(im, 4u * a, want); known_[a] = want; }
        }
        unknown_.clear();
        for (int f = 0; f < FIFOS; ++f)  // the restart below clears the core's own FIFO
            for (int i = 0; i < p_.prefill && !(p_.restart && f == p_.core); ++i)
                write(sfr_, SFR_TXF0 + 4u * f, p_.sentinel[f][i]);
        write(sfr_, SFR_CONFIG, config);
        write(sfr_, SFR_QDIV0 + 4u * p_.core, qdiv);
        const uint32_t bit = 1u << p_.core;
        // clkdiv restart and enable; the core restart bit also clears the core's own FIFO.
        write(sfr_, SFR_CTRL, (bit << 8) | (p_.restart ? bit << 4 : 0u) | bit);

        Counts c;
        uint64_t cycles = 0;
        int state = run(p_.run_cycles, c, cycles);
        int released = -1;  // not attempted
        if (state == 0) {
            write(sfr_, SFR_EVENT_SET, p_.event_release);
            state = run(p_.release_cycles, c, cycles);
            released = state == 1 ? 1 : 0;
        }
        uint32_t dbg = read(sfr_, SFR_DBG0 + 4u * p_.core);
        uint32_t flevel = read(sfr_, SFR_FLEVEL);
        std::ostringstream o;
        char buf[64];
        snprintf(buf, sizeof buf, ",%llu,%d,%d,%u,%u", (unsigned long long)cycles, state == 1 ? 1 : 0,
                 released, (dbg >> 12) & 1u, dbg & 0xFFFu);
        o << id << buf;
        uint32_t lvl[FIFOS];
        for (int f = 0; f < FIFOS; ++f) { lvl[f] = (flevel >> (4 * f)) & 0xFu; o << "," << lvl[f]; }
        for (int f = 0; f < FIFOS; ++f) {
            o << ",";
            for (uint32_t i = 0; i < lvl[f]; ++i) {
                snprintf(buf, sizeof buf, "%s%08x", i ? ":" : "", read(sfr_, SFR_RXF0 + 4u * f));
                o << buf;
            }
        }
        for (int f = 0; f < FIFOS; ++f) o << "," << c.rd[f];
        for (int f = 0; f < FIFOS; ++f) o << "," << c.wr[f];
        snprintf(buf, sizeof buf, ",%08x", (uint32_t)PROBE(aggregated_events));
        o << "," << c.qhalt << "," << c.evwait << "," << c.stall << "," << c.ramwr << buf;
        return o.str();
    }

    Vbio_bdma_wrapper* dut;
    Params p_;
    VerilatedContext* ctx_;
    uint64_t cases_ = 0;
    std::string id_;  // the case being run (trace lines)
    int pclk_div_;
    uint64_t half_ = 0;
    Bus sfr_{}, imem_[4]{};
    std::vector<uint32_t> known_;
    std::set<int> unknown_;  // core memory words the core may have written

    static void idle(Bus& b) {
        *b.psel = 0; *b.penable = 0; *b.pwrite = 0; *b.paddr = 0;
        *b.pwdata = 0; *b.pstrb = 0; *b.pprot = 0; *b.apbactive = 0;
    }
    void half_step() {
        dut->fclk = !dut->fclk; dut->hclk = dut->fclk;
        if (++half_ % pclk_div_ == 0) dut->pclk = !dut->pclk;
        dut->eval();
    }
    void pclk_posedge() {
        uint8_t prev = dut->pclk;
        for (;;) { half_step(); if (prev == 0 && dut->pclk == 1) return; prev = dut->pclk; }
    }
    void reset() {
        dut->resetn = 0; for (int i = 0; i < p_.reset_pclk; ++i) pclk_posedge();
        dut->resetn = 1; for (int i = 0; i < p_.reset_pclk; ++i) pclk_posedge();
    }
    uint32_t xact(Bus& b, uint32_t addr, uint32_t data, bool wr) {
        pclk_posedge();
        *b.psel = 1; *b.penable = 0; *b.pwrite = wr; *b.paddr = addr; *b.pwdata = wr ? data : 0;
        *b.pstrb = wr ? 0xF : 0; *b.pprot = 0; *b.apbactive = 1;
        pclk_posedge(); *b.penable = 1;
        uint32_t r = 0;
        for (int guard = 0;; ++guard) {
            pclk_posedge();
            if (*b.pready) { r = *b.prdata; break; }
            if (guard > 4096) throw std::runtime_error("APB timeout");
        }
        idle(b);
        pclk_posedge();
        return r;
    }
    void write(Bus& b, uint32_t a, uint32_t d) { xact(b, a, d, true); }
    uint32_t read(Bus& b, uint32_t a) { return xact(b, a, 0, false); }

    void trace(uint64_t cycle) {
        const int k = p_.core;
        std::cout << "trace," << id_ << "," << cycle << "," << PROBE(dbg_pc)[k];
        for (uint32_t v : {(uint32_t)PROBE(quanta_halt), (uint32_t)PROBE(penable), (uint32_t)PROBE(quantum),
                           (uint32_t)PROBE(stall), (uint32_t)PROBE(mem_valid), (uint32_t)PROBE(mem_ready),
                           (uint32_t)PROBE(mem_la_read)})
            std::cout << "," << ((v >> k) & 1u);
        std::cout << "\n";
    }
    // Run up to n fclk cycles. Returns 1 when the PC settled on spin_pc,
    // 2 on a trap, 0 when n cycles passed.
    int run(uint64_t n, Counts& c, uint64_t& cycles) {
        const int k = p_.core;
        int settled = 0;
        bool armed = false;  // the PC left spin_pc since the start
        for (uint64_t i = 0; i < n; ++i) {
            half_step(); half_step(); ++cycles;
            const uint8_t stalled = (PROBE(stall) >> k) & 1;
            if (cycles <= p_.trace_cycles) trace(cycles);
            for (int f = 0; f < FIFOS; ++f) {
                c.rd[f] += ((PROBE(mach_regfifo_rd)[k] >> f) & 1) & !stalled;
                c.wr[f] += ((PROBE(mach_regfifo_wr)[k] >> f) & 1) & !stalled;
            }
            c.qhalt += (PROBE(quanta_halt) >> k) & 1;
            c.evwait += (PROBE(stalling_for_event) >> k) & 1;
            c.stall += stalled;
            if (PROBE(ram_wr_en)[k]) { ++c.ramwr; unknown_.insert(PROBE(ram_addr)[k] % MEM_WORDS); }
            if ((PROBE(trap) >> k) & 1) return 2;
            const bool at_spin = PROBE(dbg_pc)[k] == p_.spin_pc;
            armed |= !at_spin;
            settled = (armed && at_spin) ? settled + 1 : 0;
            if (settled >= p_.settle_cycles) return 1;
        }
        return 0;
    }
};

int main(int argc, char** argv) {
    VerilatedContext ctx;
    ctx.commandArgs(argc, argv);
    Params p;
    Sweep* sw = nullptr;
    std::string line;
    std::cout << COLUMNS << "\n" << std::flush;
    try {
        while (std::getline(std::cin, line)) {
            std::istringstream is(line);
            std::string op;
            if (!(is >> op) || op[0] == '#') continue;
            if (op == "param") {
                if (sw) throw std::runtime_error("param after the first case");
                std::string k, v; is >> k >> v; p.set(k, v);
            } else if (op == "case") {
                if (!sw) sw = new Sweep(&ctx, p);
                std::string id, cfg, q, n;
                is >> id >> cfg >> q >> n;
                std::vector<uint32_t> w(num(n));
                for (auto& x : w) { std::string t; is >> t; x = (uint32_t)num(t); }
                std::cout << sw->run_case(id, (uint32_t)num(cfg), (uint32_t)num(q), w) << "\n" << std::flush;
            } else {
                throw std::runtime_error("unknown line: " + line);
            }
        }
    } catch (const std::exception& e) {
        std::cerr << "sweep_main: " << e.what() << "\n";
        delete sw;
        return 1;
    }
    delete sw;
    return 0;
}
