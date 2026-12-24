/*
 * AigaioNPU 8x8 - top level
 * Copyright (c) 2026 Anthony Georgis
 * SPDX-License-Identifier: Apache-2.0
 *
 *   host bytes <-> host port <-> 32 KB memory (4 banks) -> operands -> 8x8 array
 *                                   ^     ^                               |
 *                              sequencer  +-------- output stage <--------+
 *
 * One beat per clock flows through a fixed pipeline:
 *
 *   0  address                      sequencer
 *   1  SRAM                         memory
 *   2  decode                       operands
 *   3  multiply                     array
 *   4  shift and accumulate         array      | read a column, add the bias
 *   5                                          | shift and saturate
 *   6                                          | write
 */
`default_nettype none

module aigaio_npu (
    input  wire       clk,
    input  wire       rst_n,

    input  wire [7:0] in_data,
    input  wire       in_valid,
    output wire       in_ready,
    output wire [7:0] out_data,
    output wire       out_valid,
    input  wire       out_ready,

    output wire       busy          // a program is running
);

  localparam ACC_W = 28;           // bits of a running total

  // Host
  wire        h_req, h_we, h_gnt, start, clash, too_big;
  wire [11:0] h_addr, start_addr;
  wire [63:0] h_wdata, h_word;
  wire [31:0] cycles;

  aigaio_npu_host u_host (
      .clk(clk), .rst_n(rst_n),
      .in_data(in_data), .in_valid(in_valid), .in_ready(in_ready),
      .out_data(out_data), .out_valid(out_valid), .out_ready(out_ready),
      .h_req(h_req), .h_we(h_we), .h_addr(h_addr), .h_wdata(h_wdata), .h_gnt(h_gnt), .h_word(h_word),
      .start(start), .start_addr(start_addr), .busy(busy), .cycles(cycles), .clash(clash), .too_big(too_big)
  );

  // Sequencer (stage 0; its tags come out in stage 2)
  wire              a_re, w_re, mac_2, first_2, hdr_2, clr_2, prm_2, a_zero_2, half_2;
  wire [2:0]        prm_col_2;
  wire signed [3:0] lane_2;
  wire [11:0]       a_addr, w_addr, o_base;
  wire [63:0]       a_word, w_word;
  wire              layer_start, a_mx, w_mx;
  wire [2:0]        a_type, w_type, o_type;
  wire [7:0]        a_ref, w_ref;

  aigaio_npu_seq u_seq (
      .clk(clk), .rst_n(rst_n),
      .start(start), .start_addr(start_addr), .busy(busy), .cycles(cycles),
      .a_re(a_re), .a_addr(a_addr), .a_word(a_word), .w_re(w_re), .w_addr(w_addr),
      .mac(mac_2), .first(first_2), .hdr(hdr_2), .clr(clr_2), .prm(prm_2), .prm_col(prm_col_2),
      .a_zero(a_zero_2), .lane(lane_2), .half(half_2),
      .layer_start(layer_start), .a_type(a_type), .w_type(w_type), .o_type(o_type),
      .a_mx(a_mx), .w_mx(w_mx), .a_ref(a_ref), .w_ref(w_ref), .o_base(o_base)
  );

  // Memory
  wire        o_we;
  wire [11:0] o_addr;
  wire [63:0] o_data;

  aigaio_npu_memory u_memory (
      .clk(clk),
      .a_re(a_re), .a_addr(a_addr), .a_word(a_word),
      .w_re(w_re), .w_addr(w_addr), .w_word(w_word),
      .o_we(o_we), .o_addr(o_addr), .o_data(o_data),
      .h_req(h_req), .h_we(h_we), .h_addr(h_addr), .h_wdata(h_wdata), .h_gnt(h_gnt), .h_word(h_word),
      .clash(clash)
  );

  // Operands (stage 2)
  wire [159:0] a_3;
  wire [319:0] w_3;
  wire [7:0]  a_live_3;
  wire        ofs_en_3;
  wire [23:0] a_ofs_3, w_ofs_3;

  aigaio_npu_operands u_operands (
      .clk(clk),
      .a_type(a_type), .w_type(w_type), .a_mx(a_mx), .w_mx(w_mx), .a_ref(a_ref), .w_ref(w_ref),
      .a_word(a_word), .w_word(w_word),
      .mac(mac_2), .hdr(hdr_2), .clr(clr_2), .a_zero(a_zero_2), .lane(lane_2), .half(half_2),
      .a(a_3), .w(w_3), .a_live(a_live_3), .ofs_en(ofs_en_3), .a_ofs(a_ofs_3), .w_ofs(w_ofs_3), .too_big(too_big)
  );

  // Array (stages 3 and 4). The first beat of a pass always counts, because it clears the totals.
  reg        mac_3, first_3;
  reg  [7:0] acc_en_4;
  wire [7:0] mul_en_3 = {8{mac_3}} & (a_live_3 | {8{first_3}});
  always @(posedge clk) begin
    mac_3    <= rst_n & mac_2;
    first_3  <= first_2;
    acc_en_4 <= {8{rst_n}} & mul_en_3;
  end

  wire [7:0]         col_sel_3;
  wire [8*ACC_W-1:0] col_4;

  aigaio_npu_array #(.ACC_W(ACC_W)) u_array (
      .clk(clk), .mode4(a_type[2]),
      .a(a_3), .w(w_3), .mul_en(mul_en_3),
      .acc_en(acc_en_4), .first(first_3), .ofs_en(ofs_en_3), .a_ofs(a_ofs_3), .w_ofs(w_ofs_3),
      .col_sel(col_sel_3), .col(col_4)
  );

  // Output (stages 2 to 6)
  aigaio_npu_output #(.ACC_W(ACC_W)) u_output (
      .clk(clk), .rst_n(rst_n),
      .o_type(o_type), .o_base(o_base), .start(layer_start),
      .w_word(w_word), .prm(prm_2), .prm_col(prm_col_2),
      .col_sel(col_sel_3), .col(col_4),
      .o_we(o_we), .o_addr(o_addr), .o_data(o_data)
  );

endmodule

`default_nettype wire
