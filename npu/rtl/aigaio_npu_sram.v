/*
 * AigaioNPU 8x8 - one 8 KB memory bank, 1024 words of 64 bits, one port
 * Copyright (c) 2026 Anthony Georgis
 * SPDX-License-Identifier: Apache-2.0
 *
 * On the chip this is IHP's open-source SRAM macro. It needs most of a clock period to read,
 * so a register follows right behind it: read data comes two clocks after the address and
 * stays until the next read.
 */
`default_nettype none

module aigaio_npu_sram (
    input  wire        clk,
    input  wire        en,
    input  wire        we,
    input  wire [9:0]  addr,
    input  wire [63:0] wdata,
    output reg  [63:0] rdata
);

  wire [63:0] q;                  // from the SRAM, one clock after the address

`ifdef AIGAIO_IHP_CELLS
  RM_IHPSG13_1P_1024x64_c2_bm_bist u_macro (
      .A_CLK (clk),
      .A_MEN (en),
      .A_WEN (we),
      .A_REN (~we),
      .A_ADDR(addr),
      .A_DIN (wdata),
      .A_DLY (1'b1),              // IHP requires this pin tied high
      .A_DOUT(q),
      .A_BM  (64'hFFFF_FFFF_FFFF_FFFF),
      .A_BIST_CLK (1'b0),
      .A_BIST_EN  (1'b0),
      .A_BIST_MEN (1'b0),
      .A_BIST_WEN (1'b0),
      .A_BIST_REN (1'b0),
      .A_BIST_ADDR(10'd0),
      .A_BIST_DIN (64'd0),
      .A_BIST_BM  (64'd0)
  );
`else
  reg [63:0] mem [0:1023];
  reg [63:0] mem_q;
  always @(posedge clk) begin
    if (en &  we) mem[addr] <= wdata;
    if (en & ~we) mem_q <= mem[addr];
  end
  assign q = mem_q;
`endif

  reg  was_read;
  wire clk_q;
  always @(posedge clk) was_read <= en & ~we;
  aigaio_npu_clkgate u_gate (.clk(clk), .en(was_read), .gclk(clk_q));
  always @(posedge clk_q) rdata <= q;

endmodule
