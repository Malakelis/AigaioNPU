/*
 * AigaioNPU - 2x2 output-stationary systolic array (bit-serial MXINT8 PEs)
 * Copyright (c) 2026 Anthony Georgis
 * SPDX-License-Identifier: Apache-2.0
 *
 * Activations and their exponent offsets move right.
 * Weights and their exponent offsets move down.
 *
 *            w0_in,w0_sh    w1_in,w1_sh
 *              |              |
 *              v              v
 *  a0_in --> [PE00] --a--> [PE01]
 *  a0_sh       |w             |w
 *              v              v
 *  a1_in --> [PE10] --a--> [PE11]
 *  a1_sh
 */
`default_nettype none

module aigaio_array_mx #(
    parameter ACC_W = 28
) (
    input  wire                    clk,
    input  wire                    rst_n,
    input  wire                    acc_clr,
    input  wire [2:0]              bit_idx,
    input  wire                    last_bit,

    // left edge: one activation (+ offset) per row
    input  wire signed [7:0]       a0_in,
    input  wire [1:0]              a0_sh,
    input  wire                    a0_valid,
    input  wire signed [7:0]       a1_in,
    input  wire [1:0]              a1_sh,
    input  wire                    a1_valid,

    // top edge: one weight (+ offset) per column
    input  wire signed [7:0]       w0_in,
    input  wire [1:0]              w0_sh,
    input  wire signed [7:0]       w1_in,
    input  wire [1:0]              w1_sh,

    output wire signed [ACC_W-1:0] acc00,
    output wire signed [ACC_W-1:0] acc01,
    output wire signed [ACC_W-1:0] acc10,
    output wire signed [ACC_W-1:0] acc11
);

  // Systolic links (name = what it carries + from_to)
  wire signed [7:0] a_00_01, a_10_11;   // activations, right
  wire [1:0]        as_00_01, as_10_11; // activation offsets, right
  wire signed [7:0] w_00_10, w_01_11;   // weights, down
  wire [1:0]        ws_00_10, ws_01_11; // weight offsets, down
  wire              v_00_01, v_10_11;   // valid, right

  // Right/bottom edge outputs go nowhere
  wire signed [7:0] a_01_unused, a_11_unused, w_10_unused, w_11_unused;
  wire [1:0]        as_01_unused, as_11_unused, ws_10_unused, ws_11_unused;
  wire              v_01_unused, v_11_unused;

  // PE00: top-left
  aigaio_pe_mx #(.ACC_W(ACC_W)) pe00 (
      .clk(clk), .rst_n(rst_n), .acc_clr(acc_clr), .bit_idx(bit_idx), .last_bit(last_bit),
      .valid_in (a0_valid),
      .a_in     (a0_in),       .a_sh_in  (a0_sh),
      .w_in     (w0_in),       .w_sh_in  (w0_sh),
      .valid_out(v_00_01),
      .a_out    (a_00_01),     .a_sh_out (as_00_01),
      .w_out    (w_00_10),     .w_sh_out (ws_00_10),
      .acc      (acc00)
  );

  // PE01: top-right. Activation from PE00, weight from the top edge.
  aigaio_pe_mx #(.ACC_W(ACC_W)) pe01 (
      .clk(clk), .rst_n(rst_n), .acc_clr(acc_clr), .bit_idx(bit_idx), .last_bit(last_bit),
      .valid_in (v_00_01),
      .a_in     (a_00_01),     .a_sh_in  (as_00_01),
      .w_in     (w1_in),       .w_sh_in  (w1_sh),
      .valid_out(v_01_unused),
      .a_out    (a_01_unused), .a_sh_out (as_01_unused),
      .w_out    (w_01_11),     .w_sh_out (ws_01_11),
      .acc      (acc01)
  );

  // PE10: bottom-left. Activation from the left edge, weight from PE00.
  aigaio_pe_mx #(.ACC_W(ACC_W)) pe10 (
      .clk(clk), .rst_n(rst_n), .acc_clr(acc_clr), .bit_idx(bit_idx), .last_bit(last_bit),
      .valid_in (a1_valid),
      .a_in     (a1_in),       .a_sh_in  (a1_sh),
      .w_in     (w_00_10),     .w_sh_in  (ws_00_10),
      .valid_out(v_10_11),
      .a_out    (a_10_11),     .a_sh_out (as_10_11),
      .w_out    (w_10_unused), .w_sh_out (ws_10_unused),
      .acc      (acc10)
  );

  // PE11: bottom-right. Activation from PE10, weight from PE01.
  aigaio_pe_mx #(.ACC_W(ACC_W)) pe11 (
      .clk(clk), .rst_n(rst_n), .acc_clr(acc_clr), .bit_idx(bit_idx), .last_bit(last_bit),
      .valid_in (v_10_11),
      .a_in     (a_10_11),     .a_sh_in  (as_10_11),
      .w_in     (w_01_11),     .w_sh_in  (ws_01_11),
      .valid_out(v_11_unused),
      .a_out    (a_11_unused), .a_sh_out (as_11_unused),
      .w_out    (w_11_unused), .w_sh_out (ws_11_unused),
      .acc      (acc11)
  );

  wire _unused = &{1'b0, a_01_unused, a_11_unused, w_10_unused, w_11_unused,
                   as_01_unused, as_11_unused, ws_10_unused, ws_11_unused,
                   v_01_unused, v_11_unused};

endmodule
