/*
 * AigaioNPU 8x8 - byte FIFO between two clocks
 * Copyright (c) 2026 Anthony Georgis
 * SPDX-License-Identifier: Apache-2.0
 *
 * 8 bytes deep. Each side counts in Gray code, where one step changes one bit, so the other
 * side can sample the count at any moment and is at worst one step behind. Being behind is
 * safe: the FIFO then looks fuller to the writer, or emptier to the reader, than it is.
 */
`default_nettype none

module aigaio_npu_fifo (
    input  wire       wr_clk,
    input  wire       wr_rst_n,
    input  wire       wr_valid,
    output wire       wr_ready,
    input  wire [7:0] wr_data,

    input  wire       rd_clk,
    input  wire       rd_rst_n,
    output wire       rd_valid,
    input  wire       rd_ready,
    output wire [7:0] rd_data
);

  function [3:0] gray(input [3:0] b);
    gray = b ^ (b >> 1);
  endfunction

  reg [7:0] mem [0:7];
  reg [3:0] wr_count, wr_gray;                    // bytes written
  reg [3:0] rd_count, rd_gray;                    // bytes read
  (* keep *) reg [3:0] rd_gray_1, rd_gray_2;      // the same, seen from the other side
  (* keep *) reg [3:0] wr_gray_1, wr_gray_2;

  // Write side
  wire      push    = wr_valid & wr_ready;
  wire [3:0] wr_next = wr_count + {3'd0, push};
  assign wr_ready = (wr_gray != {~rd_gray_2[3:2], rd_gray_2[1:0]});   // not 8 ahead
  always @(posedge wr_clk) begin
    if (push) mem[wr_count[2:0]] <= wr_data;
    if (!wr_rst_n) {wr_count, wr_gray, rd_gray_1, rd_gray_2} <= 16'd0;
    else           {wr_count, wr_gray, rd_gray_1, rd_gray_2} <= {wr_next, gray(wr_next), rd_gray, rd_gray_1};
  end

  // Read side
  wire      pop     = rd_valid & rd_ready;
  wire [3:0] rd_next = rd_count + {3'd0, pop};
  assign rd_valid = (rd_gray != wr_gray_2);
  assign rd_data  = mem[rd_count[2:0]];
  always @(posedge rd_clk) begin
    if (!rd_rst_n) {rd_count, rd_gray, wr_gray_1, wr_gray_2} <= 16'd0;
    else           {rd_count, rd_gray, wr_gray_1, wr_gray_2} <= {rd_next, gray(rd_next), wr_gray, wr_gray_1};
  end

endmodule
