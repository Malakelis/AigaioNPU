/*
 * AigaioNPU 8x8 - operand decoder (one byte of one lane)
 * Copyright (c) 2026 Anthony Georgis
 * SPDX-License-Identifier: Apache-2.0
 *
 * Turns a byte into sign and magnitude: q = {s1, s0, m1[3:0], m0[3:0]}
 *
 *   8-bit types: one element, magnitude {m1, m0}, sign on both s1 and s0
 *   4-bit types: two elements, the first one in the low nibble: s0/m0 and s1/m1
 *
 * FP4 is the OCP MX E2M1 element: 0, 0.5, 1, 1.5, 2, 3, 4, 6 and their negatives.
 * It is passed on as twice its value, an integer up to 12, so nothing is lost.
 *
 * wide: pass on one 4-bit element (picked by `half`) as if it were an 8-bit one.
 *       Used for 4-bit weights with 8-bit activations.
 * swap: exchange the two elements. The PE wants its 4-bit weights that way round.
 */
`default_nettype none

module aigaio_npu_decode (
    input  wire [2:0] dtype,   // 0 INT8, 1 UINT8, 4 INT4, 5 UINT4, 6 FP4 (bit 2 = 4-bit type)
    input  wire       wide,
    input  wire       half,
    input  wire       swap,
    input  wire       zero,    // force a zero operand
    input  wire [7:0] data,
    output reg  [9:0] q
);

  // 4-bit element -> {sign, magnitude}
  function [4:0] nibble(input [2:0] t, input [3:0] v);
    if (t[1]) begin
      case (v[2:0])
        3'd5:    nibble = {v[3], 4'd6};
        3'd6:    nibble = {v[3], 4'd8};
        3'd7:    nibble = {v[3], 4'd12};
        default: nibble = {v[3], 1'b0, v[2:0]};
      endcase
    end else begin
      nibble = (v[3] & ~t[0]) ? {1'b1, -v} : {1'b0, v};
    end
  endfunction

  wire       s8 = data[7] & ~dtype[0];
  wire [7:0] m8 = s8 ? -data : data;
  wire [4:0] e0 = nibble(dtype, data[3:0]);
  wire [4:0] e1 = nibble(dtype, data[7:4]);
  wire [4:0] e  = half ? e1 : e0;

  always @(*) begin
    if (zero)           q = 10'd0;
    else if (!dtype[2]) q = {s8, s8, m8};
    else if (wide)      q = {e[4], e[4], 4'd0, e[3:0]};
    else if (swap)      q = {e0[4], e1[4], e0[3:0], e1[3:0]};
    else                q = {e1[4], e0[4], e1[3:0], e0[3:0]};
  end

endmodule
