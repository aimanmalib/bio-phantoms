// events_main: batch driver for the sweep of the BIO event register (W4).
//
// Clocking and APB come from apb_harness.h (after bio-sim's harness). Every
// case starts from a new model, so no state is carried between cases.
//
// Input (stdin), one line each:
//   param <name> <value>                     simulator settings (before the first case)
//   case <id> <start> <nhost> [<pclk> <op> <mask>]... <n0> <w>... <n1> <w>... <n2> <w>... <n3> <w>...
// All numbers accept 0x prefixes. For every case the driver resets the block,
// writes program k (n_k words, the last one a jump to itself) into core k's
// memory, writes <start> to SFR_EVENT_SET when it is not zero, then starts the
// four cores with one SFR_CTRL write. Host write i starts at pclk edge <pclk>
// after that write (or as soon as the previous host write is done), on
// SFR_EVENT_SET (op 0) or SFR_EVENT_CLR (op 1). When the host writes are done
// and every core has stayed on its last word for settle_cycles, the driver runs
// tail_cycles more and reads SFR_EVENT_STATUS.
//
// Output (stdout): a header, then one row per case:
//   id,status,done,trap,arrivals
// `status` is SFR_EVENT_STATUS (what a host reads: the verdict). `done` is 0
// when max_cycles passed first; `trap` has bit k set when core k trapped.
// `arrivals` lists, for every aclk cycle in which an aggregator input was
// valid, `<cycle>:<src>:<op>:<mask>` joined by `;`, where <cycle> counts aclk
// edges from the end of the SFR_CTRL write, <src> is h (the host path after its
// retiming stage) or 0-3 (core k), <op> is s or c and <mask> is the 24-bit
// value at the aggregator input. It says which writes arrived together.

#include "apb_harness.h"

#include <cstdio>
#include <iostream>
#include <sstream>
#include <vector>

static const char* COLUMNS = "id,status,done,trap,arrivals";
static const int CORES = 4;

struct Params {
    double fclk_mhz = 700.0;
    int reset_pclk = 16, settle_cycles = 8;
    uint64_t tail_cycles = 64, max_cycles = 20000;

    void set(const std::string& k, const std::string& v) {
        if (k == "fclk_mhz") fclk_mhz = std::stod(v);
        else if (k == "reset_pclk") reset_pclk = (int)num(v);
        else if (k == "settle_cycles") settle_cycles = (int)num(v);
        else if (k == "tail_cycles") tail_cycles = num(v);
        else if (k == "max_cycles") max_cycles = num(v);
        else throw std::runtime_error("unknown param " + k);
    }
};

struct HostWrite { uint64_t pclk; int op; uint32_t mask; };

struct Case {
    std::string id;
    uint32_t start = 0;
    std::vector<HostWrite> host;
    std::vector<uint32_t> prog[CORES];
};

class Events : public Harness {
public:
    Events(VerilatedContext* ctx, const Params& p) : p_(p), ctx_(ctx) {}

    std::string run_case(const Case& c) {
        make(ctx_, p_.fclk_mhz);
        recording_ = false;
        trap_ = 0;
        arrivals_.clear();
        reset(p_.reset_pclk);
        for (int k = 0; k < CORES; ++k) {
            spin_[k] = 4u * (uint32_t)(c.prog[k].size() - 1);
            for (size_t a = 0; a < c.prog[k].size(); ++a)
                if (c.prog[k][a]) write(imem_[k], 4u * (uint32_t)a, c.prog[k][a]);
        }
        recording_ = true;  // the start value's write is listed too (negative cycle)
        cyc_ = 0;
        if (c.start) write(sfr_, SFR_EVENT_SET, c.start);
        write(sfr_, SFR_CTRL, 0xFu << 8 | 0xFu << 4 | 0xFu);  // clkdiv restart, core restart, enable
        base_ = cyc_;
        const uint64_t base_pclk = pclk_edges();
        for (const HostWrite& h : c.host) {
            while (pclk_edges() - base_pclk < h.pclk) pclk_posedge();
            write(sfr_, h.op ? SFR_EVENT_CLR : SFR_EVENT_SET, h.mask);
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
        const uint32_t status = read(sfr_, SFR_EVENT_STATUS);
        char buf[64];
        snprintf(buf, sizeof buf, ",%08x,%d,%u,", status, done ? 1 : 0, trap_);
        std::string out = c.id + buf;
        for (size_t i = 0; i < arrivals_.size(); ++i) {
            const Arrival& a = arrivals_[i];
            snprintf(buf, sizeof buf, "%s%lld:%c:%c:%06x", i ? ";" : "",
                     (long long)a.cycle - (long long)base_, a.src, a.op, a.mask & 0xFFFFFFu);
            out += buf;
        }
        return out;
    }

private:
    Params p_;
    VerilatedContext* ctx_;
    bool recording_ = false;
    uint64_t cyc_ = 0, base_ = 0;
    uint32_t spin_[CORES] = {};
    uint32_t trap_ = 0;
    struct Arrival { uint64_t cycle; char src, op; uint32_t mask; };
    std::vector<Arrival> arrivals_;

    uint64_t pclk_edges() const { return half_ / (2 * (uint64_t)pclk_div_); }
    void add(char src, char op, uint32_t mask) { arrivals_.push_back({cyc_, src, op, mask}); }
    // Every aclk edge: the values now at the aggregator inputs are the ones the
    // next edge latches, so one call lists one cycle's writes.
    void on_fclk_rise() override {
        if (!recording_) return;
        ++cyc_;
        trap_ |= (uint32_t)PROBE(trap) & 0xFu;
        if (PROBE(host_event_set_valid_p)) add('h', 's', PROBE(host_event_set_p));
        if (PROBE(host_event_clr_valid_p)) add('h', 'c', PROBE(host_event_clr_p));
        for (int k = 0; k < CORES; ++k) {
            if ((PROBE(event_set_valid) >> k) & 1) add((char)('0' + k), 's', PROBE(event_set)[k]);
            if ((PROBE(event_clr_valid) >> k) & 1) add((char)('0' + k), 'c', PROBE(event_clr)[k]);
        }
    }
};

int main(int argc, char** argv) {
    VerilatedContext ctx;
    ctx.commandArgs(argc, argv);
    Params p;
    Events* ev = nullptr;
    std::string line;
    std::cout << COLUMNS << "\n" << std::flush;
    try {
        while (std::getline(std::cin, line)) {
            std::istringstream is(line);
            std::string op;
            if (!(is >> op) || op[0] == '#') continue;
            if (op == "param") {
                if (ev) throw std::runtime_error("param after the first case");
                std::string k, v; is >> k >> v; p.set(k, v);
            } else if (op == "case") {
                if (!ev) ev = new Events(&ctx, p);
                Case c;
                std::string t;
                is >> c.id >> t; c.start = (uint32_t)num(t);
                is >> t;
                for (uint64_t i = 0, n = num(t); i < n; ++i) {
                    std::string a, o, m; is >> a >> o >> m;
                    c.host.push_back({num(a), (int)num(o), (uint32_t)num(m)});
                }
                for (int k = 0; k < CORES; ++k) {
                    is >> t;
                    const uint64_t n = num(t);
                    if (n == 0) throw std::runtime_error("core program needs at least its last word");
                    for (uint64_t i = 0; i < n; ++i) { is >> t; c.prog[k].push_back((uint32_t)num(t)); }
                }
                if (!is) throw std::runtime_error("short case line: " + c.id);
                std::cout << ev->run_case(c) << "\n" << std::flush;
            } else {
                throw std::runtime_error("unknown line: " + line);
            }
        }
    } catch (const std::exception& e) {
        std::cerr << "events_main: " << e.what() << "\n";
        delete ev;
        return 1;
    }
    delete ev;
    return 0;
}
