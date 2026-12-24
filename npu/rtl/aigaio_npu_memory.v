/*
 * AigaioNPU 8x8 - 32 KB of memory in four banks
 * Copyright (c) 2026 Anthony Georgis
 * SPDX-License-Identifier: Apache-2.0
 *
 * Word address: {bank[1:0], row[9:0]}. Any bank can hold anything.
 *
 * In one clock the array can read activations (a) and weights (w) and write outputs (o).
 * Each bank has one port, so the program keeps the three in different banks. Then nothing
 * ever has to wait. If it does not, `clash` says so.
 *
 * The host only gets a bank in a clock where the array leaves it alone.
 */
`default_nettype none

module aigaio_npu_memory (
    input  wire        clk,

    input  wire        a_re,
    input  wire [11:0] a_addr,
    output wire [63:0] a_word,      // two clocks later

    input  wire        w_re,
    input  wire [11:0] w_addr,
    output wire [63:0] w_word,

    input  wire        o_we,
    input  wire [11:0] o_addr,
    input  wire [63:0] o_data,

    input  wire        h_req,
    input  wire        h_we,
    input  wire [11:0] h_addr,
    input  wire [63:0] h_wdata,
    output wire        h_gnt,       // the access happens in this clock
    output wire [63:0] h_word,

    output wire        clash
);

  // Who gets which bank
  function [3:0] pick(input en, input [1:0] bank);
    pick = {4{en}} & (4'd1 << bank);
  endfunction
  wire [3:0] is_a = pick(a_re, a_addr[11:10]);
  wire [3:0] is_w = pick(w_re, w_addr[11:10]);
  wire [3:0] is_o = pick(o_we, o_addr[11:10]);
  wire [3:0] is_h = pick(h_req, h_addr[11:10]) & ~(is_a | is_w | is_o);
  assign h_gnt = |is_h;
  assign clash = |((is_a & is_w) | (is_a & is_o) | (is_w & is_o));

  wire [3:0]   en = is_a | is_w | is_o | is_h;
  wire [3:0]   we = is_o | (is_h & {4{h_we}});
  wire [39:0]  addr;
  wire [255:0] wdata, rdata;
  genvar b;
  generate
    for (b = 0; b < 4; b = b + 1) begin : bank
      assign addr[10*b+:10]  = is_a[b] ? a_addr[9:0] : is_w[b] ? w_addr[9:0] : is_o[b] ? o_addr[9:0] : h_addr[9:0];
      assign wdata[64*b+:64] = is_o[b] ? o_data : h_wdata;
    end
  endgenerate

  aigaio_npu_sram u_bank0 (.clk(clk), .en(en[0]), .we(we[0]), .addr(addr[ 9: 0]), .wdata(wdata[ 63:  0]), .rdata(rdata[ 63:  0]));
  aigaio_npu_sram u_bank1 (.clk(clk), .en(en[1]), .we(we[1]), .addr(addr[19:10]), .wdata(wdata[127: 64]), .rdata(rdata[127: 64]));
  aigaio_npu_sram u_bank2 (.clk(clk), .en(en[2]), .we(we[2]), .addr(addr[29:20]), .wdata(wdata[191:128]), .rdata(rdata[191:128]));
  aigaio_npu_sram u_bank3 (.clk(clk), .en(en[3]), .we(we[3]), .addr(addr[39:30]), .wdata(wdata[255:192]), .rdata(rdata[255:192]));

  // The bank of each stream takes as long as the data
  reg [1:0] a_bank_1, w_bank_1, h_bank_1, a_bank_2, w_bank_2, h_bank_2;
  always @(posedge clk) begin
    if (a_re)  a_bank_1 <= a_addr[11:10];
    if (w_re)  w_bank_1 <= w_addr[11:10];
    if (h_gnt) h_bank_1 <= h_addr[11:10];
    {a_bank_2, w_bank_2, h_bank_2} <= {a_bank_1, w_bank_1, h_bank_1};
  end
  assign a_word = rdata[{a_bank_2, 6'd0}+:64];
  assign w_word = rdata[{w_bank_2, 6'd0}+:64];
  assign h_word = rdata[{h_bank_2, 6'd0}+:64];

endmodule
