/*
 * AigaioNPU 8x8 - turn a total into an output element (one lane)
 * Copyright (c) 2026 Anthony Georgis
 * SPDX-License-Identifier: Apache-2.0
 *
 * Shifts right and saturates. All scales in this design are powers of two, so there is no
 * multiplier here. For the integer types the software puts the rounding constant (half of
 * the last kept bit) into the bias.
 *
 * FP4 takes the shifted total in quarters. The next lower integer is enough to pick the
 * nearest FP4 value exactly, so the software adds no rounding constant for it.
 *
 * Only 8 bits of the result are needed, so each step of the shift drops the bits that no
 * later step can bring down. A dropped bit that differs from the sign means the result
 * does not fit into 8 bits.
 */
`default_nettype none

module aigaio_npu_round (
    input  wire [2:0]  dtype,   // 0 INT8, 1 UINT8, 2 low byte as it is, 4 INT4, 5 UINT4, 6 FP4
    input  wire [31:0] sum,
    input  wire [4:0]  shift,
    output reg  [7:0]  q        // 4-bit types: in the high nibble
);

  wire neg = sum[31];

  wire [22:0] by16 = shift[4] ? {{7{neg}}, sum[31:16]} : sum[22:0];
  wire [14:0] by8  = shift[3] ? by16[22:8] : by16[14:0];
  wire [10:0] by4  = shift[2] ? by8[14:4]  : by8[10:0];
  wire [8:0]  by2  = shift[1] ? by4[10:2]  : by4[8:0];
  wire [7:0]  v    = shift[0] ? by2[8:1]   : by2[7:0];

  wire fits_9 = (shift[4] | sum[31:23]  == {9{neg}})      // bits 8 and up are all the sign
              & (shift[3] | by16[22:15] == {8{neg}})
              & (shift[2] | by8[14:11]  == {4{neg}})
              & (shift[1] | by4[10:9]   == {2{neg}})
              & (shift[0] | by2[8]      == neg);
  wire fits_6 = fits_9 & (v[7:5] == {3{neg}});            // bits 5 and up
  wire fits_4 = fits_6 & (v[4:3] == {2{neg}});            // bits 3 and up

  // FP4: the thresholds are halfway between 0, 0.5, 1, 1.5, 2, 3, 4 and 6, in quarters
  wire [4:0] mag = v[4:0] ^ {5{neg}};
  reg  [2:0] fp4;
  always @(*) begin
    if      (!fits_6 || mag >= 5'd20) fp4 = 3'd7;
    else if (mag >= 5'd14)            fp4 = 3'd6;
    else if (mag >= 5'd10)            fp4 = 3'd5;
    else if (mag >= 5'd7)             fp4 = 3'd4;
    else if (mag >= 5'd5)             fp4 = 3'd3;
    else if (mag >= 5'd3)             fp4 = 3'd2;
    else if (mag >= 5'd1)             fp4 = 3'd1;
    else                              fp4 = 3'd0;
  end

  always @(*) begin
    case (dtype)
      3'd0:    q = (fits_9 & v[7] == neg) ? v : {neg, {7{~neg}}};
      3'd1:    q = v & {8{~neg}} | {8{~neg & ~fits_9}};
      3'd4:    q = {fits_4 ? v[3:0] : {neg, {3{~neg}}}, 4'd0};
      3'd5:    q = {v[3:0] & {4{~neg}} | {4{~neg & ~(fits_6 & ~v[4])}}, 4'd0};
      3'd6:    q = {neg & |fp4, fp4, 4'd0};
      default: q = v;
    endcase
  end

endmodule
