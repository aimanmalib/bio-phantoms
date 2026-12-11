// fifo_main: batch driver for the sweep of the BIO FIFOs (the third block).
//
// Clocking and APB come from apb_harness.h (after bio-sim's harness). Every
// case starts from a new model, so no state is carried between cases.
//
// Input (stdin), one line each:
//   param <name> <value>                     simulator settings (before the first case)
//   case <id> <fifo> <npre> <v>... <nhost> [<pclk> <op> <value>]... <n0> <w>... <n1> <w>... <n2> <w>... <n3> <w>...
// All numbers accept 0x prefixes. For every case the driver resets the block,
// writes program k (n_k words, the last one a jump to itself) into core k's
// memory and starts the four cores with one SFR_CTRL write (a core restart is
// the only way to start a core, and it empties the FIFOs). While the programs
// wait in a delay loop, it pushes the <npre> start values into FIFO <fifo> over
// SFR_TXF# (padded with SFR_FLEVEL reads to max_level accesses, so every level
// has the same timing) and waits preload_pclk pclk edges; that is cycle 0.
// Host operation i starts
// at pclk edge <pclk> after cycle 0 (or as soon as the previous one is
// done): op 0 writes <value> to SFR_TXF#, op 1 reads SFR_RXF#, op 2 writes the
// FIFO's bit to SFR_FIFO_CLR. When the host operations are done and every core
// has stayed on its last word for settle_cycles (or max_cycles passed), the
// driver runs tail_cycles more, turns the cores off, reads SFR_FLEVEL and then
// reads SFR_RXF# as many times as the FIFO's level says.
//
// Output (stdout): a header, then one row per case:
//   id,level,drain,hostreads,done,trap,trace
// `level` is the FIFO's SFR_FLEVEL field after the run, `drain` the values the
// draining reads returned (`:`-joined), `hostreads` the values the host's own
// SFR_RXF# reads returned, in order. `done` is 0 when max_cycles passed first;
// `trap` has bit k set when core k trapped. `trace` lists every aclk cycle in
// which the FIFO saw an operation, `;`-joined, as `<cycle>[*<n>]:<tokens>`
// (`*<n>`: the same tokens in n consecutive cycles), tokens `/`-joined:
//   hp=<v> hq hc   host push of v, host pop, host clear (after the crossing)
//   <k>p[s]=<v>    core k pushes v; `s` when core k is halted in that cycle
//   <k>q[s][=<v>]  core k pops; when not halted, the value it reads
//   W=<v>          the FIFO stores v (write strobe and writable)
//   D              the FIFO removes its head (read strobe and readable)
// <cycle> counts aclk edges from cycle 0 (negative: before it).

#include "apb_harness.h"

#include <cstdio>
#include <iostream>
#include <sstream>
#include <vector>

static const char* COLUMNS = "id,level,drain,hostreads,done,trap,trace";
static const int CORES = 4;
static const uint32_t SFR_FIFO_CLR = 0x48;

struct Params {
    double fclk_mhz = 700.0;
    int reset_pclk = 16, settle_cycles = 8, preload_pclk = 8, max_level = 8;
    uint64_t tail_cycles = 64, max_cycles = 3000;

    void set(const std::string& k, const std::string& v) {
        if (k == "fclk_mhz") fclk_mhz = std::stod(v);
        else if (k == "reset_pclk") reset_pclk = (int)num(v);
        else if (k == "settle_cycles") settle_cycles = (int)num(v);
        else if (k == "preload_pclk") preload_pclk = (int)num(v);
        else if (k == "max_level") max_level = (int)num(v);
        else if (k == "tail_cycles") tail_cycles = num(v);
        else if (k == "max_cycles") max_cycles = num(v);
        else throw std::runtime_error("unknown param " + k);
    }
};

struct HostOp { uint64_t pclk; int op; uint32_t value; };

struct Case {
    std::string id;
    int fifo = 0;
    std::vector<uint32_t> pre;
    std::vector<HostOp> host;
    std::vector<uint32_t> prog[CORES];
};

static std::string hex(uint32_t v) {
    char b[16]; snprintf(b, sizeof b, "%08x", v); return b;
}

class Fifo : public Harness {
public:
    Fifo(VerilatedContext* ctx, const Params& p) : p_(p), ctx_(ctx) {}

    std::string run_case(const Case& c) {
        make(ctx_, p_.fclk_mhz);
        f_ = c.fifo;
        recording_ = false;
        trap_ = 0;
        trace_.clear();
        reset(p_.reset_pclk);
        for (int k = 0; k < CORES; ++k) {
            spin_[k] = 4u * (uint32_t)(c.prog[k].size() - 1);
            for (size_t a = 0; a < c.prog[k].size(); ++a)
                if (c.prog[k][a]) write(imem_[k], 4u * (uint32_t)a, c.prog[k][a]);
        }
        recording_ = true;
        cyc_ = 0;
        // Start the cores (a core restart is needed to start them, and it empties
        // the FIFOs), then push the start values while their programs wait in a
        // delay loop. Always max_level APB accesses, so every level has the same timing.
        write(sfr_, SFR_CTRL, 0xFFFu);
        for (int i = 0; i < p_.preload_pclk; ++i) pclk_posedge();
        for (int i = 0; i < p_.max_level; ++i) {
            if (i < (int)c.pre.size()) write(sfr_, SFR_TXF0 + 4u * f_, c.pre[i]);
            else (void)read(sfr_, SFR_FLEVEL);
        }
        for (int i = 0; i < p_.preload_pclk; ++i) pclk_posedge();
        base_ = cyc_;
        std::string hostreads;
        const uint64_t base_pclk = pclk_edges();
        for (const HostOp& h : c.host) {
            while (pclk_edges() - base_pclk < h.pclk) pclk_posedge();
            if (h.op == 0) write(sfr_, SFR_TXF0 + 4u * f_, h.value);
            else if (h.op == 1) hostreads += (hostreads.empty() ? "" : ":") + hex(read(sfr_, SFR_RXF0 + 4u * f_));
            else write(sfr_, SFR_FIFO_CLR, 1u << f_);
        }
        int settled = 0;
        bool done = false;
        while (cyc_ - base_ < p_.max_cycles) {
            half_step(); half_step();
            bool all = true;
            for (int k = 0; k < CORES; ++k) all &= PROBE(dbg_pc)[k] == spin_[k];
            settled = all ? settled + 1 : 0;
            if (settled >= p_.settle_cycles) { done = true; break; }
        }
        for (uint64_t i = 0; i < p_.tail_cycles; ++i) { half_step(); half_step(); }
        recording_ = false;
        write(sfr_, SFR_CTRL, 0u);  // cores off: a halted read must not take a drained value
        for (int i = 0; i < p_.preload_pclk; ++i) pclk_posedge();
        const uint32_t level = (read(sfr_, SFR_FLEVEL) >> (4 * f_)) & 0xFu;
        std::string drain;
        for (uint32_t i = 0; i < level; ++i)
            drain += (i ? ":" : "") + hex(read(sfr_, SFR_RXF0 + 4u * f_));
        std::string out = c.id + "," + std::to_string(level) + "," + drain + "," + hostreads + ","
                          + (done ? "1" : "0") + "," + std::to_string(trap_) + ",";
        for (size_t i = 0; i < trace_.size(); ++i) {
            const Rec& r = trace_[i];
            out += (i ? ";" : "") + std::to_string((long long)r.cycle - (long long)base_);
            if (r.n > 1) out += "*" + std::to_string(r.n);
            out += ":" + r.tokens;
        }
        return out;
    }

private:
    Params p_;
    VerilatedContext* ctx_;
    int f_ = 0;
    bool recording_ = false;
    uint64_t cyc_ = 0, base_ = 0;
    uint32_t spin_[CORES] = {};
    uint32_t trap_ = 0;
    struct Rec { uint64_t cycle; uint64_t n; std::string tokens; };
    std::vector<Rec> trace_;

    uint64_t pclk_edges() const { return half_ / (2 * (uint64_t)pclk_div_); }

    // Every aclk edge: the strobes now at the FIFO are the ones the next edge
    // latches, so one call lists one cycle's operations.
    void on_fclk_rise() override {
        if (!recording_) return;
        ++cyc_;
        trap_ |= (uint32_t)PROBE(trap) & 0xFu;
        std::string t;
        auto add = [&t](const std::string& s) { t += (t.empty() ? "" : "/") + s; };
        if ((PROBE(push_sync) >> f_) & 1) add("hp=" + hex(PROBE(fdin_sync)[f_]));
        if ((PROBE(pull_sync) >> f_) & 1) add("hq");
        if (PROBE(do_fifo_clr_aclk) && ((PROBE(fifo_to_reset_aclk) >> f_) & 1)) add("hc");
        for (int k = 0; k < CORES; ++k) {
            const bool halted = (PROBE(stall) >> k) & 1;
            const std::string id(1, (char)('0' + k));
            if ((PROBE(mach_regfifo_wr)[k] >> f_) & 1)
                add(id + "p" + (halted ? "s" : "") + "=" + hex(PROBE(mach_regfifo_wdata)[k]));
            if ((PROBE(mach_regfifo_rd)[k] >> f_) & 1)
                add(id + "q" + (halted ? "s" : "=" + hex(PROBE(regfifo_rdata)[f_])));
        }
        if (t.empty()) return;
        if (PROBE(regfifo_we)[f_] && PROBE(regfifo_writable)[f_]) add("W=" + hex(PROBE(regfifo_wdata)[f_]));
        if (PROBE(regfifo_re)[f_] && PROBE(regfifo_readable)[f_]) add("D");
        if (!trace_.empty() && trace_.back().tokens == t && trace_.back().cycle + trace_.back().n == cyc_)
            ++trace_.back().n;
        else
            trace_.push_back({cyc_, 1, t});
    }
};

int main(int argc, char** argv) {
    VerilatedContext ctx;
    ctx.commandArgs(argc, argv);
    Params p;
    Fifo* fifo = nullptr;
    std::string line;
    std::cout << COLUMNS << "\n" << std::flush;
    try {
        while (std::getline(std::cin, line)) {
            std::istringstream is(line);
            std::string op;
            if (!(is >> op) || op[0] == '#') continue;
            if (op == "param") {
                if (fifo) throw std::runtime_error("param after the first case");
                std::string k, v; is >> k >> v; p.set(k, v);
            } else if (op == "case") {
                if (!fifo) fifo = new Fifo(&ctx, p);
                Case c;
                std::string t;
                is >> c.id >> t; c.fifo = (int)num(t);
                if (c.fifo < 0 || c.fifo > 3) throw std::runtime_error("fifo out of range: " + c.id);
                is >> t;
                for (uint64_t i = 0, n = num(t); i < n; ++i) { is >> t; c.pre.push_back((uint32_t)num(t)); }
                if ((int)c.pre.size() > p.max_level) throw std::runtime_error("more start values than max_level: " + c.id);
                is >> t;
                for (uint64_t i = 0, n = num(t); i < n; ++i) {
                    std::string a, o, v; is >> a >> o >> v;
                    c.host.push_back({num(a), (int)num(o), (uint32_t)num(v)});
                }
                for (int k = 0; k < CORES; ++k) {
                    is >> t;
                    const uint64_t n = num(t);
                    if (n == 0) throw std::runtime_error("core program needs at least its last word");
                    for (uint64_t i = 0; i < n; ++i) { is >> t; c.prog[k].push_back((uint32_t)num(t)); }
                }
                if (!is) throw std::runtime_error("short case line: " + c.id);
                std::cout << fifo->run_case(c) << "\n" << std::flush;
            } else {
                throw std::runtime_error("unknown line: " + line);
            }
        }
    } catch (const std::exception& e) {
        std::cerr << "fifo_main: " << e.what() << "\n";
        delete fifo;
        return 1;
    }
    delete fifo;
    return 0;
}
