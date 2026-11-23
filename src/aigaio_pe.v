/*
 * AigaioNPU - simple INT8 processing element (output-stationary)
 * Copyright (c) 2026 Anthony Georgis
 * SPDX-License-Identifier: Apache-2.0
 */
`default_nettype none

module aigaio_pe (
    input  wire               clk,
    input  wire               rst_n,
    input  wire               acc_clr,   // clear the running total
    input  wire               valid_in,  // a_in/w_in hold real data this cycle
    input  wire signed [7:0]  a_in,      // activation, arrives from the left
    input  wire signed [7:0]  w_in,      // weight, arrives from above
    output reg                valid_out, // passed along with the data
    output reg  signed [7:0]  a_out,     // activation, sent to the right
    output reg  signed [7:0]  w_out,     // weight, sent down
    output reg  signed [20:0] acc        // running total of a*w
);

  always @(posedge clk) begin
    if (!rst_n) begin
      a_out     <= 0;
      w_out     <= 0;
      valid_out <= 0;
      acc       <= 0;
    end else begin
      // 1) pass the inputs to the neighbors (this is the "systolic" part)
      a_out     <= a_in;
      w_out     <= w_in;
      valid_out <= valid_in;

      // 2) multiply and add to the running total
      if (acc_clr)
        acc <= 0;
      else if (valid_in)
        acc <= acc + a_in * w_in;
    end
  end

endmodule
