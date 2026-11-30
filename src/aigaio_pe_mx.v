/*
 * AigaioNPU - bit-serial MXINT8 processing element (output-stationary)
 * Copyright (c) 2026 Anthony Georgis
 * SPDX-License-Identifier: Apache-2.0
 *
 * Signed multiply-accumulate with one activation bit per clock (no multiplier),
 * with MX block scaling:
 *
 *     acc += (a * w) << (a_sh + w_sh)
 *
 * a_sh / w_sh are the block-exponent offsets (0..3) of the activation's and the
 * weight's MX block, relative to a reference exponent the host keeps
 * (see docs/mxint8.md).
 *
 * For each set activation bit, the PE adds a shifted weight. The sign bit contributes
 * a negative term: bit 7 for INT8, or bit 3 for INT4 (last_bit marks it; the top
 * shortens the beat to 4 clocks). The block-exponent offsets are added to the shift
 * amount. With a_sh = w_sh = 0 this is plain INT8.
 * Activation offsets travel right, weight offsets travel down.
 */
`default_nettype none

module aigaio_pe_mx #(
    parameter ACC_W = 28
) (
    input  wire                    clk,
    input  wire                    rst_n,
    input  wire                    acc_clr,    // clear the running total
    input  wire [2:0]              bit_idx,    // which bit of a we're on (0..7, or 0..3 in INT4), shared
    input  wire                    last_bit,   // last bit of the beat = sign bit of a (bit 7 INT8, bit 3 INT4)
    input  wire                    valid_in,   // a_in/w_in hold real data
    input  wire signed [7:0]       a_in,       // INT8 or INT4 activation, from the left
    input  wire [1:0]              a_sh_in,    // its block-exponent offset, from the left
    input  wire signed [7:0]       w_in,       // weight (MXINT8 element), from above
    input  wire [1:0]              w_sh_in,    // its block-exponent offset, from above
    output wire                    valid_out,
    output wire signed [7:0]       a_out,
    output wire [1:0]              a_sh_out,
    output wire signed [7:0]       w_out,
    output wire [1:0]              w_sh_out,
    output reg  signed [ACC_W-1:0] acc         // running total (fixed point, see docs)
);

  // Operand registers: hold one (a, w) pair + offsets for a whole beat
  reg signed [7:0] a_q, w_q;
  reg [1:0]        a_sh_q, w_sh_q;
  reg              v_q;

  always @(posedge clk) begin
    if (!rst_n) begin
      a_q    <= 0;
      w_q    <= 0;
      a_sh_q <= 0;
      w_sh_q <= 0;
      v_q    <= 0;
    end else if (last_bit) begin   // end of beat: take the next pair
      a_q    <= a_in;
      w_q    <= w_in;
      a_sh_q <= a_sh_in;
      w_sh_q <= w_sh_in;
      v_q    <= valid_in;
    end
  end

  assign a_out     = a_q;
  assign w_out     = w_q;
  assign a_sh_out  = a_sh_q;
  assign w_sh_out  = w_sh_q;
  assign valid_out = v_q;

  // The current bit of a
  wire a_bit = a_q[bit_idx];

  // Total shift = bit position + block exponents: 0..(7+3+3) = 0..13
  wire [3:0] shamt = {1'b0, bit_idx} + {2'b00, a_sh_q} + {2'b00, w_sh_q};

  // The last activation bit is negative in two's complement: bit 7 for INT8, bit 3 for INT4.
  // Instead of building acc+x and acc-x (two wide adders), negate the 9-bit weight before
  // shifting (9 bits, since -(-128) = +128) so both cases use the same accumulator adder.
  wire signed [8:0] w_ext = w_q;
  wire signed [8:0] w_eff = last_bit ? -w_ext : w_ext;

  // w_eff shifted left by shamt. 9-bit << 13 needs 22 bits (|128 << 13| = 2^20).
  wire signed [21:0] w_wide    = w_eff;
  wire signed [21:0] w_shifted = w_wide <<< shamt;

  // What to add this clock (sign-extended to the accumulator width).
  // Both branches must be signed: an unsigned {..} here would zero-extend negative w.
  wire signed [ACC_W-1:0] addend = a_bit ? w_shifted : 22'sd0;   // signed zero, so w_shifted is sign-extended

  always @(posedge clk) begin
    if (!rst_n || acc_clr)
      acc <= 0;
    else if (v_q)
      acc <= acc + addend;     // single adder; the subtract on the sign bit is in w_eff
  end

endmodule
