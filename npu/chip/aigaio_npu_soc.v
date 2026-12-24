/*
 * AigaioNPU 8x8 - everything inside the pad ring
 * Copyright (c) 2026 Anthony Georgis
 * SPDX-License-Identifier: Apache-2.0
 *
 * The host port runs on the host's own clock (io_clk), the NPU on clk. The two need not
 * be related, so clk can be swept to measure speed and power without touching the host.
 */
`default_nettype none

module aigaio_npu_soc (
    input  wire       clk,
    input  wire       rst_n,        // may change at any time

    input  wire       io_clk,
    input  wire [7:0] in_data,      // the byte port, all in step with io_clk
    input  wire       in_valid,
    output wire       in_ready,
    output wire [7:0] out_data,
    output wire       out_valid,
    input  wire       out_ready,

    output wire       busy
);

  // Reset starts at once and ends in step with each clock
  reg [1:0] core_rst_q, io_rst_q;
  always @(posedge clk or negedge rst_n)
    if (!rst_n) core_rst_q <= 2'd0;
    else        core_rst_q <= {core_rst_q[0], 1'b1};
  always @(posedge io_clk or negedge rst_n)
    if (!rst_n) io_rst_q <= 2'd0;
    else        io_rst_q <= {io_rst_q[0], 1'b1};
  wire core_rst_n = core_rst_q[1];
  wire io_rst_n   = io_rst_q[1];

  wire [7:0] to_npu, from_npu;
  wire       to_npu_valid, to_npu_ready, from_npu_valid, from_npu_ready;

  aigaio_npu_fifo u_in (
      .wr_clk(io_clk), .wr_rst_n(io_rst_n), .wr_valid(in_valid), .wr_ready(in_ready), .wr_data(in_data),
      .rd_clk(clk), .rd_rst_n(core_rst_n), .rd_valid(to_npu_valid), .rd_ready(to_npu_ready), .rd_data(to_npu)
  );

  aigaio_npu u_npu (
      .clk(clk), .rst_n(core_rst_n),
      .in_data(to_npu), .in_valid(to_npu_valid), .in_ready(to_npu_ready),
      .out_data(from_npu), .out_valid(from_npu_valid), .out_ready(from_npu_ready),
      .busy(busy)
  );

  aigaio_npu_fifo u_out (
      .wr_clk(clk), .wr_rst_n(core_rst_n), .wr_valid(from_npu_valid), .wr_ready(from_npu_ready), .wr_data(from_npu),
      .rd_clk(io_clk), .rd_rst_n(io_rst_n), .rd_valid(out_valid), .rd_ready(out_ready), .rd_data(out_data)
  );

endmodule
