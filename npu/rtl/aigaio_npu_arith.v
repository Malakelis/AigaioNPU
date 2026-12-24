/*
 * AigaioNPU 8x8 - small adder and multiplier for the PEs
 * Copyright (c) 2026 Anthony Georgis
 * SPDX-License-Identifier: Apache-2.0
 *
 * Plain rows of full adders. Synthesis would make faster and larger ones out of `+` and `*`,
 * but there are 64 PEs. Only their totals, 28 bits wide, need a faster adder to reach 100 MHz.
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

// Carry-select adder: every group of G bits adds twice at the same time, without and with a
// carry coming in, and the real carry picks the result. W must be a multiple of G.
// (A carry-increment adder is smaller on paper, but synthesis turns it back into a slow chain.)
module aigaio_npu_add_fast #(
    parameter W = 28,
    parameter G = 7
) (
    input  wire [W-1:0] a,
    input  wire [W-1:0] b,
    input  wire         ci,
    output wire [W-1:0] s,
    output wire         co
);
  wire [W/G:0] c;                          // into each group
  assign c[0] = ci;
  assign co   = c[W/G];
  genvar k;
  generate
    for (k = 0; k < W / G; k = k + 1) begin : g
      if (k == 0) begin : first
        aigaio_npu_add #(.W(G)) u_add (.a(a[0+:G]), .b(b[0+:G]), .ci(ci), .s(s[0+:G]), .co(c[1]));
      end else begin : other
        wire [G-1:0] s0, s1;
        wire         c0, c1;
        aigaio_npu_add #(.W(G)) u_add0 (.a(a[G*k+:G]), .b(b[G*k+:G]), .ci(1'b0), .s(s0), .co(c0));
        aigaio_npu_add #(.W(G)) u_add1 (.a(a[G*k+:G]), .b(b[G*k+:G]), .ci(1'b1), .s(s1), .co(c1));
        assign s[G*k+:G] = c[k] ? s1 : s0;
        assign c[k+1]    = c0 | (c1 & c[k]);
      end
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
