/*
 * AigaioNPU - bit-serial INT8 processing element (output-stationary)
 * Copyright (c) 2026 Anthony Georgis
 * SPDX-License-Identifier: Apache-2.0
 *
 * Bit-serial INT8 multiply-accumulate (acc += a * w) without a dedicated multiplier.
 * One multiply takes a "beat" of 8 clocks. bit_idx (0..7) is shared by all PEs.
 *
 * Process one activation bit per clock:
 *     if a[i] == 1:  acc += w << i
 * Bit 7 is the sign bit of a two's-complement number (worth -128), so on
 * bit 7 we SUBTRACT instead of add. After 8 clocks, acc has gained exactly a*w.
 *
 * Systolic movement: new operands are captured at the END of a beat
 * (when bit_idx == 7), so a neighbor sees them one beat later.
 */
`default_nettype none

module aigaio_pe_bs (
    input  wire               clk,
    input  wire               rst_n,
    input  wire               acc_clr,    // clear the running total
    input  wire [2:0]         bit_idx,    // which bit of a we're on (0..7), shared
    input  wire               valid_in,   // a_in/w_in hold real data
    input  wire signed [7:0]  a_in,       // activation, from the left
    input  wire signed [7:0]  w_in,       // weight, from above
    output wire               valid_out,  // passed along with the data
    output wire signed [7:0]  a_out,      // activation, to the right
    output wire signed [7:0]  w_out,      // weight, down
    output reg  signed [20:0] acc         // running total
);

  // Operand registers: hold one (a, w) pair for a whole beat
  reg signed [7:0] a_q, w_q;
  reg              v_q;

  wire last_bit = (bit_idx == 3'd7);

  always @(posedge clk) begin
    if (!rst_n) begin
      a_q <= 0;
      w_q <= 0;
      v_q <= 0;
    end else if (last_bit) begin   // end of beat: take the next pair
      a_q <= a_in;
      w_q <= w_in;
      v_q <= valid_in;
    end
  end

  assign a_out     = a_q;
  assign w_out     = w_q;
  assign valid_out = v_q;

  // The current bit of a
  wire a_bit = a_q[bit_idx];

  // w shifted left by the bit position (worth 2^i). Sign-extended to 16 bits.
  wire signed [15:0] w_wide    = w_q;
  wire signed [15:0] w_shifted = w_wide <<< bit_idx;

  // What to add this clock: w_shifted if the bit is 1, otherwise 0
  wire signed [20:0] addend = a_bit ? w_shifted : 21'sd0;

  always @(posedge clk) begin
    if (!rst_n || acc_clr)
      acc <= 0;
    else if (v_q) begin
      if (last_bit)
        acc <= acc - addend;   // sign bit: worth -128, so subtract
      else
        acc <= acc + addend;
    end
  end

endmodule
