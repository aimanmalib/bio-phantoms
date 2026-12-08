// apb_harness.h: the clocking model and APB transactor shared by the sweep
// drivers (sweep_main.cpp, events_main.cpp).
//
// Both follow bio-sim's harness (sim/sim_main.cpp in
// https://github.com/baochip/bio-sim, Apache-2.0, Copyright the bio-sim
// authors). This file is not that harness.
#pragma once

#include "Vbio_bdma_wrapper.h"
#include "Vbio_bdma_wrapper___024root.h"
#include "verilated.h"

#include <cstdint>
#include <stdexcept>
#include <string>

#define PROBE(sig) (dut->rootp->bio_bdma_wrapper__DOT__bio_bdma__DOT__##sig)

// APB offsets on the main port (bio-sim's SFR table).
enum : uint32_t {
    SFR_CTRL = 0x00, SFR_CONFIG = 0x08, SFR_FLEVEL = 0x0C, SFR_TXF0 = 0x10,
    SFR_RXF0 = 0x20, SFR_EVENT_SET = 0x38, SFR_EVENT_CLR = 0x3C, SFR_EVENT_STATUS = 0x40,
    SFR_QDIV0 = 0x50, SFR_DBG0 = 0x90,
};

static inline uint64_t num(const std::string& s) { return std::stoull(s, nullptr, 0); }

struct Bus {  // one APB slave port of the wrapper
    CData *psel, *penable, *pwrite, *apbactive, *pstrb, *pprot, *pready;
    SData *paddr;
    IData *pwdata, *prdata;
};
#define BUS(PFX) Bus{&dut->PFX##PSEL, &dut->PFX##PENABLE, &dut->PFX##PWRITE, &dut->PFX##APBACTIVE, \
                     &dut->PFX##PSTRB, &dut->PFX##PPROT, &dut->PFX##PREADY, \
                     &dut->PFX##PADDR, &dut->PFX##PWDATA, &dut->PFX##PRDATA}

// One model of the wrapper with its clocks and APB ports. A driver derives
// from it; `on_fclk_rise` is called after every rising fclk edge.
class Harness {
public:
    virtual ~Harness() { drop(); }

protected:
    Vbio_bdma_wrapper* dut = nullptr;
    int pclk_div_ = 16;
    uint64_t half_ = 0;
    Bus sfr_{}, imem_[4]{};

    virtual void on_fclk_rise() {}

    // A new model at power-on, every input idle, clocks low, reset asserted.
    void make(VerilatedContext* ctx, double fclk_mhz) {
        drop();
        dut = new Vbio_bdma_wrapper{ctx};
        pclk_div_ = (fclk_mhz >= 700.0) ? 16 : 8;  // as bio-sim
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
    }
    void drop() {
        if (dut) { dut->final(); delete dut; dut = nullptr; }
    }

    static void idle(Bus& b) {
        *b.psel = 0; *b.penable = 0; *b.pwrite = 0; *b.paddr = 0;
        *b.pwdata = 0; *b.pstrb = 0; *b.pprot = 0; *b.apbactive = 0;
    }
    void half_step() {
        dut->fclk = !dut->fclk; dut->hclk = dut->fclk;
        if (++half_ % pclk_div_ == 0) dut->pclk = !dut->pclk;
        dut->eval();
        if (dut->fclk) on_fclk_rise();
    }
    void pclk_posedge() {
        uint8_t prev = dut->pclk;
        for (;;) { half_step(); if (prev == 0 && dut->pclk == 1) return; prev = dut->pclk; }
    }
    void reset(int pclks) {
        dut->resetn = 0; for (int i = 0; i < pclks; ++i) pclk_posedge();
        dut->resetn = 1; for (int i = 0; i < pclks; ++i) pclk_posedge();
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
};
