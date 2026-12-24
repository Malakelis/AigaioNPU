/*
 * AigaioNPU 8x8 - the PE array
 * Copyright (c) 2026 Anthony Georgis
 * SPDX-License-Identifier: Apache-2.0
 *
 * PE (i, j) accumulates activation lane i times weight column j:
 *
 *              w column 0   w column 1  ...
 *   a lane 0      PE00         PE01
 *   a lane 1      PE10         PE11
 *   ...
 *
 * All PEs work on the same beat at the same time. The operand registers sit at the edge and
 * drive rows and columns, so there is no skew and no operand register in a PE. What all PEs
 * need (mode4, first, col_sel) has one register per row.
 *
 * Every row has its own clock gates. A row whose activation is zero has nothing to add,
 * so its 8 PEs get no clock for that beat.
 */
`default_nettype none

module aigaio_npu_array #(
    parameter ACC_W = 28
) (
    input  wire               clk,
    input  wire               mode4,
    input  wire [159:0]       a,         // 8 lanes of 10 bits, a copy per half
    input  wire [319:0]       w,         // 8 columns of 10 bits, a copy per two rows
    input  wire [7:0]         mul_en,    // per lane: a and w hold a beat that counts
    input  wire [7:0]         acc_en,    // per lane: the product registers do
    input  wire               first,     // with a and w: the first beat of new totals
    input  wire               ofs_en,    // new block scales:
    input  wire [23:0]        a_ofs,     // 8 lanes of 3 bits
    input  wire [23:0]        w_ofs,     // 8 columns of 3 bits
    input  wire [7:0]         col_sel,   // one-hot: which column to read next
    output wire [8*ACC_W-1:0] col        // its totals, one per lane, one clock later
);

  genvar i, j, b;
  generate
    for (i = 0; i < 8; i = i + 1) begin : row
      wire               clk_mul, clk_acc, clk_ofs;
      wire [8*ACC_W-1:0] acc;

      // Set at the start of a layer, long before the first beat
      (* keep *) reg mode4_q;
      always @(posedge clk) mode4_q <= mode4;

      (* keep *) reg       first_q;
      (* keep *) reg [7:0] col_sel_q;
      always @(posedge clk) begin
        first_q   <= first;
        col_sel_q <= col_sel;
      end

      aigaio_npu_clkgate u_gate_mul (.clk(clk), .en(mul_en[i]), .gclk(clk_mul));
      aigaio_npu_clkgate u_gate_acc (.clk(clk), .en(acc_en[i]), .gclk(clk_acc));
      aigaio_npu_clkgate u_gate_ofs (.clk(clk), .en(ofs_en),    .gclk(clk_ofs));

      for (j = 0; j < 8; j = j + 1) begin : pe
        aigaio_npu_pe #(.ACC_W(ACC_W)) u_pe (
            .clk_mul(clk_mul), .clk_acc(clk_acc), .clk_ofs(clk_ofs), .mode4(mode4_q),
            .a(a[80*(j/4)+10*i+:10]), .w(w[80*(i/2)+10*j+:10]), .first(first_q),
            .a_ofs(a_ofs[3*i+:3]), .w_ofs(w_ofs[3*j+:3]),
            .acc(acc[ACC_W*j+:ACC_W])
        );
      end

      // Read-out: bit b of the selected column
      for (b = 0; b < ACC_W; b = b + 1) begin : bits
        wire [7:0] bit_of;
        for (j = 0; j < 8; j = j + 1) begin : cols
          assign bit_of[j] = acc[ACC_W*j+b];
        end
        assign col[ACC_W*i+b] = |(bit_of & col_sel_q);
      end
    end
  endgenerate

endmodule
