/*
 * AigaioNPU 8x8 - processing element
 * Copyright (c) 2026 Anthony Georgis
 * SPDX-License-Identifier: Apache-2.0
 *
 * Multiplies and accumulates one beat per clock. Output-stationary: the total stays here.
 *
 *   8-bit mode:  acc += (a * w)               << (a_ofs + w_ofs)
 *   4-bit mode:  acc += (a1 * w1 + a0 * w0)*16 << (a_ofs + w_ofs)
 *
 * Operands arrive as sign and magnitude (aigaio_npu_decode.v). The multiplier is four
 * 4x4 unsigned ones:
 *
 *   a1*w1 << 8  +  (a1*w0 + a0*w1) << 4  +  a0*w0
 *
 * With 4-bit weights swapped, the two middle products are exactly the two that 4-bit mode
 * needs, already lined up. Only the outer two have to be switched off, so the second
 * multiplication per clock is nearly free. That is where the factor 16 comes from.
 *
 * a_ofs and w_ofs are the block-exponent offsets of the activation's and the weight's
 * MX block. They stay 0 for plain integer types. Each PE keeps their sum: it arrives long
 * before it is needed, so neither the way across the array nor the addition costs time.
 *
 * There is no reset: `first` starts a new total, and the sequencer only reads totals
 * that it has started.
 *
 * There are 64 of these, so the adders are written out (aigaio_npu_arith.v).
 */
`default_nettype none

module aigaio_npu_pe #(
    parameter ACC_W = 28
) (
    input  wire             clk_mul,   // clock of the product register
    input  wire             clk_acc,   // clock of the total
    input  wire             clk_ofs,   // clock of the shift
    input  wire             mode4,
    input  wire [9:0]       a,         // {s1, s0, m1, m0}
    input  wire [9:0]       w,         // the same, 4-bit weights swapped. 8-bit: at most 128
    input  wire             first,     // the product is the first of a new total
    input  wire [2:0]       a_ofs,
    input  wire [2:0]       w_ofs,
    output reg  [ACC_W-1:0] acc
);

  // ---- Multiply ----

  wire [3:0] a1 = a[7:4], a0 = a[3:0];
  wire [3:0] w1 = w[7:4], w0 = w[3:0];
  wire       neg  = a[8] ^ w[9];           // sign of the result (4-bit mode: of a0 * its weight)
  wire       flip = a[9] ^ w[8] ^ neg;     // 4-bit mode: the other product has the other sign

  // An 8-bit weight is at most 128, so if w1 has its top bit set the other three are 0 and
  // the last row of a1*w1 needs no adder.
  wire [7:0] p00, p10, p01;
  wire [6:0] p11_low;
  wire [3:0] a1_outer = a1 & {4{~mode4}};
  aigaio_npu_mul #(.N(4)) u_00 (.a(a0 & {4{~mode4}}), .b(w0), .p(p00));
  aigaio_npu_mul #(.N(4)) u_10 (.a(a1),               .b(w0), .p(p10));
  aigaio_npu_mul #(.N(4)) u_01 (.a(a0),               .b(w1), .p(p01));
  aigaio_npu_mul #(.N(3)) u_11 (.a(a1_outer),         .b(w1[2:0]), .p(p11_low));
  wire [6:0] p11 = p11_low | {a1_outer & {4{w1[3]}}, 3'd0};

  // The middle two: a0*w1 + a1*w0, or a0*w1 - a1*w0 if their signs differ
  wire [7:0] mid;
  wire       mid_c;
  aigaio_npu_add #(.W(8)) u_mid (.a(p01), .b(p10 ^ {8{flip}}), .ci(flip), .s(mid), .co(mid_c));
  wire       mid_8   = mid_c & ~flip;
  wire       mid_neg = ~mid_c & flip;      // below zero, only possible in 4-bit mode

  // All together. In 4-bit mode the outer products are 0, so a negative sum only has to
  // be extended.
  wire [10:0] high;
  wire        high_c;
  aigaio_npu_add #(.W(11)) u_sum (
      .a({p11, p00[7:4]}), .b({2'd0, mid_8, mid}), .ci(1'b0), .s(high), .co(high_c));
  wire [15:0] product = {mid_neg, high[10:8] | {3{mid_neg}}, high[7:0], p00[3:0]};

  // -x is ~x + 1. The + 1 waits until the accumulator adds it as its carry-in.
  reg [15:0] product_q;
  reg        neg_q;
  always @(posedge clk_mul) begin
    product_q <= product ^ {16{neg}};
    neg_q     <= neg;
  end

  // ---- Scale by the block exponents ----

  // Shifting copies of neg_q in keeps ~x + 1 correct
  reg  [3:0]  shift;
  always @(posedge clk_ofs) shift <= a_ofs + w_ofs;
  wire [16:0] by1 = shift[0] ? {product_q, neg_q} : {product_q[15], product_q};
  wire [18:0] by2 = shift[1] ? {by1, {2{neg_q}}}  : {{2{by1[16]}}, by1};
  wire [22:0] by4 = shift[2] ? {by2, {4{neg_q}}}  : {{4{by2[18]}}, by2};
  wire [30:0] by8 = shift[3] ? {by4, {8{neg_q}}}  : {{8{by4[22]}}, by4};

  // ---- Accumulate ----

  wire [31:0]      addend = {by8[30], by8};
  wire [ACC_W-1:0] next;
  wire             next_c;
  aigaio_npu_add_fast #(.W(ACC_W), .G(7)) u_acc (
      .a(acc & {ACC_W{~first}}), .b(addend[ACC_W-1:0]), .ci(neg_q), .s(next), .co(next_c));

  always @(posedge clk_acc) acc <= next;

endmodule
