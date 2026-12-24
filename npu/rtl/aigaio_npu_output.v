/*
 * AigaioNPU 8x8 - output stage
 * Copyright (c) 2026 Anthony Georgis
 * SPDX-License-Identifier: Apache-2.0
 *
 * At the end of a pass the array is read one column per clock. Each column has a parameter
 * word {shift, bias} that came with the weights:
 *
 *   out = round((total + bias) >> shift)      for all 8 lanes at once
 *
 * and that makes one 64-bit output word. 4-bit outputs put two columns into a word.
 */
`default_nettype none

module aigaio_npu_output #(
    parameter ACC_W = 28
) (
    input  wire               clk,
    input  wire               rst_n,

    input  wire [2:0]         o_type,
    input  wire [11:0]        o_base,
    input  wire               start,     // start of a layer: write from o_base on

    input  wire [63:0]        w_word,    // {.., shift[36:32], bias from bit 0 up}, in step with prm
    input  wire               prm,       // it is a parameter word
    input  wire [2:0]         prm_col,   // for this column

    output wire [7:0]         col_sel,   // to the array, one clock before the column comes
    input  wire [8*ACC_W-1:0] col,

    output wire               o_we,
    output reg  [11:0]        o_addr,
    output reg  [63:0]        o_data
);

  // prm is 1 in stage 2. The column's total is complete in stage 4.
  reg       prm_3, prm_4, prm_5, prm_6;
  reg [2:0] col_3, col_4, col_5, col_6;

  always @(posedge clk) begin
    if (!rst_n) {prm_3, prm_4, prm_5, prm_6} <= 4'd0;
    else        {prm_3, prm_4, prm_5, prm_6} <= {prm, prm_3, prm_4, prm_5};
    {col_3, col_4, col_5, col_6} <= {prm_col, col_3, col_4, col_5};
  end

  wire clk_2, clk_3, clk_4, clk_5;
  aigaio_npu_clkgate u_gate_2 (.clk(clk), .en(prm),   .gclk(clk_2));
  aigaio_npu_clkgate u_gate_3 (.clk(clk), .en(prm_3), .gclk(clk_3));
  aigaio_npu_clkgate u_gate_4 (.clk(clk), .en(prm_4), .gclk(clk_4));
  aigaio_npu_clkgate u_gate_5 (.clk(clk), .en(prm_5), .gclk(clk_5));

  reg [ACC_W-1:0] bias_3, bias_4;
  reg [4:0]       shift_3, shift_4, shift_5;
  always @(posedge clk_2) {shift_3, bias_3} <= {w_word[36:32], w_word[ACC_W-1:0]};
  always @(posedge clk_3) {shift_4, bias_4} <= {shift_3, bias_3};
  always @(posedge clk_4) shift_5 <= shift_4;

  assign col_sel = {7'd0, prm_3} << col_3;

  genvar i;
  generate
    for (i = 0; i < 8; i = i + 1) begin : lane
      reg  signed [ACC_W-1:0] sum_5;
      wire [ACC_W-1:0]        sum_next;
      wire                    sum_c;
      wire signed [31:0]      wide_5 = sum_5;
      wire [7:0]              q;

      aigaio_npu_add_fast #(.W(ACC_W), .G(7)) u_bias (
          .a(col[ACC_W*i+:ACC_W]), .b(bias_4), .ci(1'b0), .s(sum_next), .co(sum_c));
      always @(posedge clk_4) sum_5 <= sum_next;

      // Set at the start of a layer, long before its first output
      (* keep *) reg [2:0] o_type_q;
      always @(posedge clk) o_type_q <= o_type;

      aigaio_npu_round u_round (.dtype(o_type_q), .sum(wide_5), .shift(shift_5), .q(q));

      always @(posedge clk_5)
        o_data[8*i+:8] <= o_type[2] ? {q[7:4], o_data[8*i+4+:4]} : q;
    end
  endgenerate

  assign o_we = prm_6 & (~o_type[2] | col_6[0]);

  always @(posedge clk) begin
    if (start)     o_addr <= o_base;
    else if (o_we) o_addr <= o_addr + 12'd1;
  end

endmodule
