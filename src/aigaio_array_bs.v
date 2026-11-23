/*
 * AigaioNPU - 2x2 output-stationary systolic array, BIT-SERIAL PEs (aigaio_pe_bs)
 *  Same wiring as aigaio_array.v; each step now takes one 8-clock beat.
 * Copyright (c) 2026 Anthony Georgis
 * SPDX-License-Identifier: Apache-2.0
 *
 *            w0_in          w1_in
 *              |              |
 *              v              v
 *  a0_in --> [PE00] --a--> [PE01]
 *              |w             |w
 *              v              v
 *  a1_in --> [PE10] --a--> [PE11]
 *
 *  Activations move RIGHT, weights move DOWN, each sum stays in its PE.
 */
`default_nettype none

module aigaio_array_bs (
    input  wire               clk,
    input  wire               rst_n,
    input  wire               acc_clr,     // clear all four accumulators
    input  wire [2:0]         bit_idx,     // shared bit counter 0..7 (one beat)

    // left edge: one activation per row
    input  wire signed [7:0]  a0_in,
    input  wire               a0_valid,
    input  wire signed [7:0]  a1_in,
    input  wire               a1_valid,

    // top edge: one weight per column
    input  wire signed [7:0]  w0_in,
    input  wire signed [7:0]  w1_in,

    // results: one per PE
    output wire signed [20:0] acc00,
    output wire signed [20:0] acc01,
    output wire signed [20:0] acc10,
    output wire signed [20:0] acc11
);

  // ---------------------------------------------------------------
  // Wires BETWEEN PEs (the systolic links)
  // name = what it carries + from_to
  // ---------------------------------------------------------------
  wire signed [7:0] a_00_01;    // activation: PE00 -> PE01 (right)
  wire signed [7:0] a_10_11;    // activation: PE10 -> PE11 (right)
  wire signed [7:0] w_00_10;    // weight:     PE00 -> PE10 (down)
  wire signed [7:0] w_01_11;    // weight:     PE01 -> PE11 (down)
  wire              v_00_01;    // valid:      PE00 -> PE01 (right)
  wire              v_10_11;    // valid:      PE10 -> PE11 (right)

  // Outputs on the right/bottom edges go nowhere (no neighbor).
  // Connecting them to named wires keeps the linter quiet.
  wire signed [7:0] a_01_unused, a_11_unused, w_10_unused, w_11_unused;
  wire              v_01_unused, v_11_unused;

  // ---------------------------------------------------------------
  // PE00: top-left. Gets a0 from the left edge, w0 from the top edge.
  // (done as an example)
  // ---------------------------------------------------------------
  aigaio_pe_bs pe00 (
      .clk       (clk),
      .rst_n     (rst_n),
      .acc_clr   (acc_clr),
      .bit_idx   (bit_idx),
      .valid_in  (a0_valid),
      .a_in      (a0_in),
      .w_in      (w0_in),
      .valid_out (v_00_01),
      .a_out     (a_00_01),
      .w_out     (w_00_10),
      .acc       (acc00)
  );

  // ---------------------------------------------------------------
  // PE01: top-right. Activation comes from PE00, weight from the top edge.
  // Nothing to its right, so a_out/valid_out stay unconnected.
  // ---------------------------------------------------------------
  aigaio_pe_bs pe01 (
      .clk       (clk),
      .rst_n     (rst_n),
      .acc_clr   (acc_clr),
      .bit_idx   (bit_idx),
      .valid_in  (v_00_01),     // from PE00 (travels with the activation)
      .a_in      (a_00_01),     // from PE00
      .w_in      (w1_in),       // top edge, column 1
      .valid_out (v_01_unused), // nothing to the right
      .a_out     (a_01_unused), // nothing to the right
      .w_out     (w_01_11),     // down to PE11
      .acc       (acc01)
  );

  // ---------------------------------------------------------------
  // PE10: bottom-left. Activation from the left edge, weight from PE00.
  // Nothing below it, so w_out stays unconnected.
  // ---------------------------------------------------------------
  aigaio_pe_bs pe10 (
      .clk       (clk),
      .rst_n     (rst_n),
      .acc_clr   (acc_clr),
      .bit_idx   (bit_idx),
      .valid_in  (a1_valid),    // left edge, row 1
      .a_in      (a1_in),       // left edge, row 1
      .w_in      (w_00_10),     // from PE00
      .valid_out (v_10_11),     // right to PE11
      .a_out     (a_10_11),     // right to PE11
      .w_out     (w_10_unused), // nothing below
      .acc       (acc10)
  );

  // ---------------------------------------------------------------
  // PE11: bottom-right. Activation from PE10, weight from PE01.
  // Nothing to its right or below.
  // ---------------------------------------------------------------
  aigaio_pe_bs pe11 (
      .clk       (clk),
      .rst_n     (rst_n),
      .acc_clr   (acc_clr),
      .bit_idx   (bit_idx),
      .valid_in  (v_10_11),     // from PE10
      .a_in      (a_10_11),     // from PE10
      .w_in      (w_01_11),     // from PE01
      .valid_out (v_11_unused), // nothing to the right
      .a_out     (a_11_unused), // nothing to the right
      .w_out     (w_11_unused), // nothing below
      .acc       (acc11)
  );

  wire _unused = &{1'b0, a_01_unused, a_11_unused, w_10_unused, w_11_unused,
                   v_01_unused, v_11_unused};

endmodule
