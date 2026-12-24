/*
 * AigaioNPU 8x8 - clock gate
 * Copyright (c) 2026 Anthony Georgis
 * SPDX-License-Identifier: Apache-2.0
 *
 * gclk follows clk only in clocks where en was high before the rising edge.
 */
`default_nettype none

module aigaio_npu_clkgate (
    input  wire clk,
    input  wire en,
    output wire gclk
);

`ifdef AIGAIO_IHP_CELLS
  (* keep *) sg13g2_lgcp_1 u_gate (.CLK(clk), .GATE(en), .GCLK(gclk));
`else
  reg en_q;
  always @(*) if (!clk) en_q = en;   // latch: en may only change the clock while clk is low
  assign gclk = clk & en_q;
`endif

endmodule
