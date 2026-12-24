/*
 * AigaioNPU 8x8 - small adder and multiplier for the PEs
 * Copyright (c) 2026 Anthony Georgis
 * SPDX-License-Identifier: Apache-2.0
 *
 * Plain rows of full adders. Synthesis would make faster and larger ones out of `+` and `*`,
 * but the PEs have time to spare, and there are 64 of them.
 */
`default_nettype none

// Ripple-carry adder
module aigaio_npu_add #(
    parameter W = 8
) (
    input  wire [W-1:0] a,
    input  wire [W-1:0] b,
    input  wire         ci,
    output wire [W-1:0] s,
    output wire         co
);
  wire [W:0]   c;
  wire [W-1:0] x = a ^ b;
  assign c[0] = ci;
  assign s    = x ^ c[W-1:0];
  assign co   = c[W];
  genvar i;
  generate
    for (i = 0; i < W; i = i + 1) begin : g
      assign c[i+1] = (a[i] & b[i]) | (x[i] & c[i]);
    end
  endgenerate
endmodule

// 4 x N bit unsigned multiplier: one row of adders per bit of b
module aigaio_npu_mul #(
    parameter N = 4
) (
    input  wire [3:0]   a,
    input  wire [N-1:0] b,
    output wire [N+3:0] p
);
  wire [4:0] row [0:N-1];                  // the sum so far, without its finished low bits
  assign row[0] = {1'b0, a & {4{b[0]}}};
  assign p[0]   = row[0][0];
  genvar i;
  generate
    for (i = 1; i < N; i = i + 1) begin : g
      aigaio_npu_add #(.W(4)) u_add (
          .a(row[i-1][4:1]), .b(a & {4{b[i]}}), .ci(1'b0), .s(row[i][3:0]), .co(row[i][4]));
      assign p[i] = row[i][0];
    end
  endgenerate
  assign p[N+3:N] = row[N-1][4:1];
endmodule
