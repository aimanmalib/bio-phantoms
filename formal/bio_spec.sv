// SystemVerilog mirror of spec/bio_spec.py: decode() and effects().
//
// Purely combinational. Register sets are 32-bit masks (bit n = xn); x0 never
// appears in `reads` or `writes`. FIFO sets are 4-bit masks (bit i = FIFO i).
// The core configuration and the register table come from bio_spec_pkg, which
// tools/spec_sv.py generates from spec/bio_params.json and spec/bio_spec.py;
// nothing here is copied by hand from the RTL. `make spec-sv` compares this
// module with the Python specification on random words.
//
// Mnemonics are not mirrored: two words with the same legality, length,
// register sets and effects are equivalent for the phantom-register map.

module bio_spec
  import bio_spec_pkg::*;
#(
  parameter int REGS           = BIO_REGS,
  parameter bit COMPRESSED     = BIO_COMPRESSED,
  parameter bit MUL            = BIO_MUL,
  parameter bit DIV            = BIO_DIV,
  parameter bit COUNTERS       = BIO_COUNTERS,
  parameter bit COUNTERS64     = BIO_COUNTERS64,
  parameter bit X20_READ_HALTS = BIO_X20_READ_HALTS
) (
  input  logic [31:0] word,
  input  logic [31:0] event_mask,       // value of x27
  input  logic [31:0] events,           // the shared event register
  output logic        len4,             // 1: 4-byte instruction, 0: 2-byte
  output logic        legal,
  output logic [31:0] reads,
  output logic [31:0] writes,
  output logic        trap,             // illegal, ECALL or EBREAK
  output logic [3:0]  pops,
  output logic [3:0]  pushes,
  output logic        quantum_halt,
  output logic        event_wait,
  output logic [31:0] io_writes,
  output logic [31:0] undefined_reads,
  output logic [31:0] ignored_writes
);

  typedef struct packed {
    logic        ok;    // legal before the register-count check
    logic        sys;   // ECALL, EBREAK or C.EBREAK
    logic [31:0] r;     // registers read (x0 may be set)
    logic [31:0] w;     // registers written (x0 may be set)
  } dec_t;

  function automatic logic [31:0] onehot(input logic [4:0] x);
    return 32'd1 << x;
  endfunction

  // ---- 32-bit instructions (RV32I + Zmmul/M per parameters + counters) ----
  function automatic dec_t dec32(input logic [31:0] w);
    logic [6:0]  op, f7;
    logic [4:0]  rd, rs1, rs2;
    logic [2:0]  f3;
    logic [11:0] csr;
    logic        counter;
    dec_t d;
    op = w[6:0]; rd = w[11:7]; f3 = w[14:12]; rs1 = w[19:15]; rs2 = w[24:20];
    f7 = w[31:25]; csr = w[31:20];
    d = '0;
    case (op)
      7'h37, 7'h17, 7'h6F: begin                       // lui, auipc, jal
        d.ok = 1'b1; d.w = onehot(rd);
      end
      7'h67: if (f3 == 3'd0) begin                     // jalr
        d.ok = 1'b1; d.r = onehot(rs1); d.w = onehot(rd);
      end
      7'h63: if (f3 != 3'd2 && f3 != 3'd3) begin       // branches
        d.ok = 1'b1; d.r = onehot(rs1) | onehot(rs2);
      end
      7'h03: if (f3 inside {3'd0, 3'd1, 3'd2, 3'd4, 3'd5}) begin   // loads
        d.ok = 1'b1; d.r = onehot(rs1); d.w = onehot(rd);
      end
      7'h23: if (f3 <= 3'd2) begin                     // stores
        d.ok = 1'b1; d.r = onehot(rs1) | onehot(rs2);
      end
      7'h13: begin                                     // OP-IMM
        d.ok = (f3 != 3'd1 && f3 != 3'd5) || (f3 == 3'd1 && f7 == 7'h00)
            || (f3 == 3'd5 && (f7 == 7'h00 || f7 == 7'h20));
        d.r = onehot(rs1); d.w = onehot(rd);
      end
      7'h33: begin                                     // OP
        if (f7 == 7'h01) d.ok = f3[2] ? DIV : MUL;
        else d.ok = f7 == 7'h00 || (f7 == 7'h20 && (f3 == 3'd0 || f3 == 3'd5));
        d.r = onehot(rs1) | onehot(rs2); d.w = onehot(rd);
      end
      7'h0F: d.ok = f3 == 3'd0;                        // fence: rd, rs1 ignored
      7'h73: begin                                     // SYSTEM
        if (w == 32'h0000_0073 || w == 32'h0010_0073) begin
          d.ok = 1'b1; d.sys = 1'b1;
        end else begin
          counter = csr inside {12'hC00, 12'hC01, 12'hC02}
                 || (COUNTERS64 && csr inside {12'hC80, 12'hC81, 12'hC82});
          if (COUNTERS && f3[1] && rs1 == 5'd0 && counter) begin
            d.ok = 1'b1; d.w = onehot(rd);
          end
        end
      end
      default: ;
    endcase
    return d;
  endfunction

  // ---- 16-bit instructions (RV32C without F/D) ----------------------------
  function automatic dec_t dec16(input logic [15:0] h);
    logic [1:0] quad, f2;
    logic [2:0] f3;
    logic       b12;
    logic [4:0] r_hi, r_lo, rp_hi, rp_lo;
    dec_t d;
    quad = h[1:0]; f3 = h[15:13]; b12 = h[12]; f2 = h[11:10];
    r_hi = h[11:7]; r_lo = h[6:2];
    rp_hi = {2'b01, h[9:7]}; rp_lo = {2'b01, h[4:2]};
    d = '0;
    case (quad)
      2'd0: case (f3)
        3'd0: begin d.ok = h[12:5] != 8'd0; d.r = onehot(5'd2); d.w = onehot(rp_lo); end
        3'd2: begin d.ok = 1'b1; d.r = onehot(rp_hi); d.w = onehot(rp_lo); end
        3'd6: begin d.ok = 1'b1; d.r = onehot(rp_hi) | onehot(rp_lo); end
        default: ;
      endcase
      2'd1: case (f3)
        3'd0: begin                                    // c.nop / c.addi
          d.ok = 1'b1;
          if (r_hi != 5'd0) begin d.r = onehot(r_hi); d.w = onehot(r_hi); end
        end
        3'd1: begin d.ok = 1'b1; d.w = onehot(5'd1); end       // c.jal
        3'd2: begin d.ok = 1'b1; d.w = onehot(r_hi); end       // c.li
        3'd3: begin                                    // c.addi16sp / c.lui
          d.ok = b12 || r_lo != 5'd0;
          if (r_hi == 5'd2) begin d.r = onehot(5'd2); d.w = onehot(5'd2); end
          else d.w = onehot(r_hi);
        end
        3'd4: begin                                    // shifts, c.andi, register ALU
          d.ok = (f2 == 2'd2) || !b12;
          d.r = onehot(rp_hi) | ((f2 == 2'd3) ? onehot(rp_lo) : 32'd0);
          d.w = onehot(rp_hi);
        end
        3'd5: d.ok = 1'b1;                             // c.j
        default: begin d.ok = 1'b1; d.r = onehot(rp_hi); end   // c.beqz, c.bnez
      endcase
      2'd2: case (f3)
        3'd0: begin d.ok = !b12; d.r = onehot(r_hi); d.w = onehot(r_hi); end
        3'd2: begin d.ok = r_hi != 5'd0; d.r = onehot(5'd2); d.w = onehot(r_hi); end
        3'd4: begin
          if (r_lo != 5'd0) begin                      // c.mv / c.add
            d.ok = 1'b1;
            d.r = onehot(r_lo) | (b12 ? onehot(r_hi) : 32'd0);
            d.w = onehot(r_hi);
          end else if (r_hi != 5'd0) begin             // c.jr / c.jalr
            d.ok = 1'b1; d.r = onehot(r_hi); d.w = b12 ? onehot(5'd1) : 32'd0;
          end else begin                               // c.ebreak (or reserved)
            d.ok = b12; d.sys = b12;
          end
        end
        3'd6: begin d.ok = 1'b1; d.r = onehot(5'd2) | onehot(r_lo); end
        default: ;
      endcase
      default: ;
    endcase
    return d;
  endfunction

  localparam logic [31:0] AVAIL = (REGS >= 32) ? 32'hFFFF_FFFF : (32'd1 << REGS) - 32'd1;

  dec_t d;
  logic x20_read;

  always_comb begin
    len4 = word[1:0] == 2'b11;
    if (len4) d = dec32(word);
    else if (COMPRESSED) d = dec16(word[15:0]);
    else d = '0;
    legal = d.ok && ((d.r | d.w) & ~AVAIL) == 32'd0;
    reads = legal ? d.r & ~32'd1 : 32'd0;
    writes = legal ? d.w & ~32'd1 : 32'd0;
    trap = !legal || d.sys;

    x20_read = !trap && X20_READ_HALTS && reads[BIO_QUANTUM_REG];
    pops = trap ? 4'd0 : reads[BIO_FIFO_BASE +: 4];
    pushes = trap ? 4'd0 : writes[BIO_FIFO_BASE +: 4];
    quantum_halt = !trap && (writes[BIO_QUANTUM_REG] || x20_read);
    event_wait = !trap && reads[BIO_EVENT_WAIT_REG] && (event_mask & events) == 32'd0;
    io_writes = trap ? 32'd0 : writes & BIO_IO_WRITE_MASK;
    undefined_reads = trap ? 32'd0
        : reads & BIO_TABLE_MASK & ~BIO_READABLE_MASK
          & ~(x20_read ? onehot(5'(BIO_QUANTUM_REG)) : 32'd0);
    ignored_writes = trap ? 32'd0 : writes & BIO_TABLE_MASK & ~BIO_WRITABLE_MASK;
  end

endmodule
