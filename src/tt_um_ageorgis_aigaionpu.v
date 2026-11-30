/*
 * AigaioNPU - Tiny Tapeout top module
 * Copyright (c) 2026 Anthony Georgis
 * SPDX-License-Identifier: Apache-2.0
 *
 * Connects the 2x2 systolic array to the chip's pins.
 *
 * PINS
 *   ui_in[7:0]   data byte going in
 *   uio_in[2:0]  command (see table)
 *   uio_in[3]    GO: the command runs ONCE each time GO goes 0 -> 1
 *   uo_out[7:0]  the selected result byte
 *   (all uio pins are inputs, so uio_oe = 0)
 *
 * COMMANDS (uio_in[2:0])
 *   0 LOAD_A0  ui_in -> activation for row 0
 *   1 LOAD_A1  ui_in -> activation for row 1
 *   2 LOAD_W0  ui_in -> weight for column 0
 *   3 LOAD_W1  ui_in -> weight for column 1
 *   4 STEP     push a0, a1, w0, w1 into the array (row 1 / column 1 one clock later)
 *   5 CLEAR    zero all four accumulators
 *   6 SELECT   ui_in[1:0] = which PE (0=PE00, 1=PE01, 2=PE10, 3=PE11)
 *              ui_in[3:2] = which byte of its result (0=low, 1=middle, 2=high)
 *   7 (unused)
 *
 * A 2x2 matrix multiply C = A x W:
 *   CLEAR
 *   for each k:  LOAD_A0 A[0][k], LOAD_A1 A[1][k], LOAD_W0 W[k][0], LOAD_W1 W[k][1], STEP
 *   for each PE and byte: SELECT, then read uo_out
 */
`default_nettype none

module tt_um_ageorgis_aigaionpu (
    input  wire [7:0] ui_in,    // Dedicated inputs
    output wire [7:0] uo_out,   // Dedicated outputs
    input  wire [7:0] uio_in,   // IOs: Input path
    output wire [7:0] uio_out,  // IOs: Output path
    output wire [7:0] uio_oe,   // IOs: Enable path (active high: 0=input, 1=output)
    input  wire       ena,      // always 1 when the design is powered, so you can ignore it
    input  wire       clk,      // clock
    input  wire       rst_n     // reset_n - low to reset
);

  // Command codes
  localparam CMD_LOAD_A0 = 3'd0;
  localparam CMD_LOAD_A1 = 3'd1;
  localparam CMD_LOAD_W0 = 3'd2;
  localparam CMD_LOAD_W1 = 3'd3;
  localparam CMD_STEP    = 3'd4;
  localparam CMD_CLEAR   = 3'd5;
  localparam CMD_SELECT  = 3'd6;

  wire [2:0] cmd = uio_in[2:0];

  // ---------------------------------------------------------------
  // 1) GO strobe: run each command exactly once
  //    The host changes pins slowly and not in sync with our clock,
  //    so GO first passes through 2 flip-flops (a synchronizer),
  //    then we look for the moment it goes 0 -> 1.
  // ---------------------------------------------------------------
  reg go_sync1, go_sync2, go_prev;
  always @(posedge clk) begin
    if (!rst_n) begin
      go_sync1 <= 1'b0;
      go_sync2 <= 1'b0;
      go_prev  <= 1'b0;
    end else begin
      go_sync1 <= uio_in[3];
      go_sync2 <= go_sync1;
      go_prev  <= go_sync2;
    end
  end
  wire go = go_sync2 & ~go_prev;   // one-cycle pulse on each GO rising edge

  // ---------------------------------------------------------------
  // 2) Command decoder + holding registers
  // ---------------------------------------------------------------
  reg signed [7:0] a0_r, a1_r, w0_r, w1_r;
  reg [1:0] sel_pe, sel_byte;

  always @(posedge clk) begin
    if (!rst_n) begin
      a0_r <= 0; a1_r <= 0; w0_r <= 0; w1_r <= 0;
      sel_pe <= 0; sel_byte <= 0;
    end else if (go) begin
      case (cmd)
        CMD_LOAD_A0: a0_r <= ui_in;
        CMD_LOAD_A1: a1_r <= ui_in;
        CMD_LOAD_W0: w0_r <= ui_in;
        CMD_LOAD_W1: w1_r <= ui_in;
        CMD_SELECT: begin
          sel_pe   <= ui_in[1:0];
          sel_byte <= ui_in[3:2];
        end
        default: ;   // STEP and CLEAR are handled below
      endcase
    end
  end

  wire step  = go && (cmd == CMD_STEP);    // 1-clock pulse
  wire clear = go && (cmd == CMD_CLEAR);   // 1-clock pulse

  // ---------------------------------------------------------------
  // 3) Skew (the wave): row 1 and column 1 start one clock later.
  //    a1_r / w1_r don't change during a STEP (the next command needs
  //    another GO press), so only the valid bit needs delaying.
  // ---------------------------------------------------------------
  reg step_d;
  always @(posedge clk) begin
    if (!rst_n) step_d <= 1'b0;
    else        step_d <= step;
  end

  // ---------------------------------------------------------------
  // 4) The 2x2 systolic array
  // ---------------------------------------------------------------
  wire signed [20:0] acc00, acc01, acc10, acc11;

  aigaio_array array (
      .clk      (clk),
      .rst_n    (rst_n),
      .acc_clr  (clear),
      .a0_in    (a0_r),
      .a0_valid (step),      // row 0 now
      .a1_in    (a1_r),
      .a1_valid (step_d),    // row 1 one clock later
      .w0_in    (w0_r),
      .w1_in    (w1_r),
      .acc00    (acc00),
      .acc01    (acc01),
      .acc10    (acc10),
      .acc11    (acc11)
  );

  // ---------------------------------------------------------------
  // 5) Output picker: one PE, one byte of its 21-bit result
  //    (sign-extended to 24 bits = 3 bytes)
  // ---------------------------------------------------------------
  reg signed [20:0] acc_sel;
  always @(*) begin
    case (sel_pe)
      2'd0:    acc_sel = acc00;
      2'd1:    acc_sel = acc01;
      2'd2:    acc_sel = acc10;
      default: acc_sel = acc11;
    endcase
  end

  wire [23:0] acc_ext = {{3{acc_sel[20]}}, acc_sel};

  reg [7:0] out_byte;
  always @(*) begin
    case (sel_byte)
      2'd0:    out_byte = acc_ext[7:0];
      2'd1:    out_byte = acc_ext[15:8];
      default: out_byte = acc_ext[23:16];
    endcase
  end

  assign uo_out  = out_byte;
  assign uio_out = 8'b0;   // not driving any uio pins
  assign uio_oe  = 8'b0;   // all uio pins are inputs

  // List all unused inputs to prevent warnings
  wire _unused = &{ena, uio_in[7:4], 1'b0};

endmodule
