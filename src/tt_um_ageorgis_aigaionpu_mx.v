/*
 * AigaioNPU - Tiny Tapeout top module
 * Copyright (c) 2026 Anthony Georgis
 * SPDX-License-Identifier: Apache-2.0
 *
 * 2x2 bit-serial systolic array with MXINT8 block scaling
 * and selectable INT8/INT4 activation precision. On top of plain INT8:
 *   - command 7 LOAD_SH: the four MX block-exponent offsets (2 bits each)
 *   - results are 28-bit accumulators, sign-extended to 32 bits (4 bytes) on readout
 *   - CLEAR ui_in[0] picks the activation precision for the next job: 0 = INT8, 1 = INT4
 * After reset every offset is 0 and the precision is INT8, so the chip behaves exactly like plain INT8.
 *
 * PINS
 *   ui_in[7:0]   data byte going in
 *   uio_in[2:0]  command (see table)
 *   uio_in[3]    GO: the command runs ONCE each time GO goes 0 -> 1
 *   uo_out[7:0]  the selected result byte
 *
 * COMMANDS (uio_in[2:0])
 *   0 LOAD_A0  ui_in -> activation for row 0      (INT8/MXINT8 element, or INT4 in ui_in[3:0])
 *   1 LOAD_A1  ui_in -> activation for row 1
 *   2 LOAD_W0  ui_in -> weight for column 0
 *   3 LOAD_W1  ui_in -> weight for column 1
 *   4 STEP     push a0, a1, w0, w1 (and their offsets) into the array.
 *              Leave at least 16 clocks between STEPs (8 in INT4 mode).
 *   5 CLEAR    zero all four accumulators; ui_in[0] = precision (0 = INT8, 1 = INT4 activations)
 *   6 SELECT   ui_in[1:0] = which PE, ui_in[3:2] = which byte (0..3) of its result (28 bits, sign-extended to 32)
 *   7 LOAD_SH  ui_in[1:0] = a0 offset, [3:2] = a1 offset, [5:4] = w0 offset, [7:6] = w1 offset
 *              (offset = block exponent - reference exponent, 0..3; only needs
 *               re-sending when a new MX block starts, i.e. every 32 STEPs)
 *
 * Result: acc = sum_k((a_k * w_k) << (a_sh_k + w_sh_k))   (offsets can differ per block)
 *         real value = acc * 2^(refA + refW - 12)      (host does this, see docs/mxint8.md)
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

  localparam CMD_LOAD_A0 = 3'd0;
  localparam CMD_LOAD_A1 = 3'd1;
  localparam CMD_LOAD_W0 = 3'd2;
  localparam CMD_LOAD_W1 = 3'd3;
  localparam CMD_STEP    = 3'd4;
  localparam CMD_CLEAR   = 3'd5;
  localparam CMD_SELECT  = 3'd6;
  localparam CMD_LOAD_SH = 3'd7;

  wire [2:0] cmd = uio_in[2:0];

  // ---------------------------------------------------------------
  // 1) GO strobe (2-flop synchronizer + rising-edge detect)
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
  reg [7:0]        sh_r;            // {w1_sh, w0_sh, a1_sh, a0_sh}
  reg [1:0]        sel_pe, sel_byte;
  reg              p4;             // 1 = INT4 activations (4-clock beats), set by CLEAR

  always @(posedge clk) begin
    if (!rst_n) begin
      a0_r <= 0; a1_r <= 0; w0_r <= 0; w1_r <= 0;
      sh_r <= 0;
      sel_pe <= 0; sel_byte <= 0;
      p4 <= 1'b0;
    end else if (go) begin
      case (cmd)
        CMD_LOAD_A0: a0_r <= ui_in;
        CMD_LOAD_A1: a1_r <= ui_in;
        CMD_LOAD_W0: w0_r <= ui_in;
        CMD_LOAD_W1: w1_r <= ui_in;
        CMD_LOAD_SH: sh_r <= ui_in;
        CMD_SELECT: begin
          sel_pe   <= ui_in[1:0];
          sel_byte <= ui_in[3:2];
        end
        CMD_CLEAR:  p4 <= ui_in[0];   // precision for this job (acc clear is handled below)
        default: ;   // STEP is handled below
      endcase
    end
  end

  wire step  = go && (cmd == CMD_STEP);
  wire clear = go && (cmd == CMD_CLEAR);

  // ---------------------------------------------------------------
  // 3) Beat timing (bit-serial)
  //    INT8: a beat is 8 clocks (bits 0..7 of a, bit 7 = sign).
  //    INT4: a beat is 4 clocks (bits 0..3 of a, bit 3 = sign), so the minimum STEP spacing
  //          drops from 16 to 8 clocks.
  //    The PE does the same math either way; only where the beat ends (= the sign bit) changes.
  // ---------------------------------------------------------------
  reg [2:0] bit_idx;
  wire beat_end = p4 ? (bit_idx[1:0] == 2'd3) : (bit_idx == 3'd7);
  always @(posedge clk) begin
    if (!rst_n)        bit_idx <= 3'd0;
    else if (beat_end) bit_idx <= 3'd0;
    else               bit_idx <= bit_idx + 3'd1;
  end

  //    Staging: on STEP, copy the loaded numbers AND the offsets together,
  //    so each operand carries the offset of the block it belongs to.
  reg signed [7:0] a0_s, a1_s, w0_s, w1_s;
  reg [7:0]        sh_s;
  always @(posedge clk) begin
    if (!rst_n) begin
      a0_s <= 0; a1_s <= 0; w0_s <= 0; w1_s <= 0;
      sh_s <= 0;
    end else if (step) begin
      a0_s <= a0_r; a1_s <= a1_r; w0_s <= w0_r; w1_s <= w1_r;
      sh_s <= sh_r;
    end
  end

  reg row0_pending, row1_pending;
  always @(posedge clk) begin
    if (!rst_n) begin
      row0_pending <= 1'b0;
      row1_pending <= 1'b0;
    end else begin
      if (step)          row0_pending <= 1'b1;
      else if (beat_end) row0_pending <= 1'b0;

      if (beat_end)      row1_pending <= row0_pending;
    end
  end

  // ---------------------------------------------------------------
  // 4) The 2x2 systolic array (bit-serial MXINT8 PEs)
  // ---------------------------------------------------------------
  localparam ACC_W = 28;   // 2^27 headroom: 127 worst-case raw products (each up to 2^20)
  wire signed [ACC_W-1:0] acc00, acc01, acc10, acc11;

  aigaio_array_mx #(.ACC_W(ACC_W)) array (
      .clk      (clk),
      .rst_n    (rst_n),
      .acc_clr  (clear),
      .bit_idx  (bit_idx),
      .last_bit (beat_end),
      .a0_in    (a0_s),
      .a0_sh    (sh_s[1:0]),
      .a0_valid (row0_pending),
      .a1_in    (a1_s),
      .a1_sh    (sh_s[3:2]),
      .a1_valid (row1_pending),
      .w0_in    (w0_s),
      .w0_sh    (sh_s[5:4]),
      .w1_in    (w1_s),
      .w1_sh    (sh_s[7:6]),
      .acc00    (acc00),
      .acc01    (acc01),
      .acc10    (acc10),
      .acc11    (acc11)
  );

  // ---------------------------------------------------------------
  // 5) Output picker: one PE, one byte of its 32-bit result
  // ---------------------------------------------------------------
  reg signed [ACC_W-1:0] acc_sel;
  always @(*) begin
    case (sel_pe)
      2'd0:    acc_sel = acc00;
      2'd1:    acc_sel = acc01;
      2'd2:    acc_sel = acc10;
      default: acc_sel = acc11;
    endcase
  end

  wire signed [31:0] acc_ext = acc_sel;   // sign-extend 28 -> 32 bits

  reg [7:0] out_byte;
  always @(*) begin
    case (sel_byte)
      2'd0:    out_byte = acc_ext[7:0];
      2'd1:    out_byte = acc_ext[15:8];
      2'd2:    out_byte = acc_ext[23:16];
      default: out_byte = acc_ext[31:24];
    endcase
  end

  assign uo_out  = out_byte;
  assign uio_out = 8'b0;
  assign uio_oe  = 8'b0;

  wire _unused = &{ena, uio_in[7:4], 1'b0};

endmodule
