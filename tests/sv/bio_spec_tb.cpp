// Verilator testbench for formal/bio_spec.sv, used by tools/spec_sv.py.
// Reads "word event_mask events" (hex) per line on stdin and prints the
// module outputs in the column order of tools/spec_sv.py COLUMNS (hex).
#include <cstdio>
#include <memory>
#include "Vbio_spec.h"
#include "verilated.h"

int main(int argc, char** argv) {
    auto ctx = std::make_unique<VerilatedContext>();
    ctx->commandArgs(argc, argv);
    auto m = std::make_unique<Vbio_spec>(ctx.get());
    unsigned w, mask, ev;
    while (std::scanf("%x %x %x", &w, &mask, &ev) == 3) {
        m->word = w;
        m->event_mask = mask;
        m->events = ev;
        m->eval();
        std::printf("%x %x %x %x %x %x %x %x %x %x %x %x\n",
                    m->len4, m->legal, m->reads, m->writes, m->trap, m->pops,
                    m->pushes, m->quantum_halt, m->event_wait, m->io_writes,
                    m->undefined_reads, m->ignored_writes);
    }
    m->final();
    return 0;
}
