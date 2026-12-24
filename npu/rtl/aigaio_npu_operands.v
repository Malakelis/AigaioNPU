/*
 * AigaioNPU 8x8 - operand preparation
 * Copyright (c) 2026 Anthony Georgis
 * SPDX-License-Identifier: Apache-2.0
 *
 * Sits between the SRAM and the array, and takes one activation word and one weight word
 * per clock (one byte per lane, one byte per column):
 *
 *   mac  the words are operands: decode them into the operand registers
 *   hdr  the words hold the scale byte of each lane's and column's next MX block:
 *        keep its distance from the layer's reference exponent
 *
 * Lane shift: an image is cut into 8 vertical strips, one per lane. A kernel that hangs
 * over the edge of its strip needs a pixel of a neighbour, so lane i can take the byte of
 * lane i + lane. Outside the image it gets zeros.
 *
 * Scale bytes are OCP MX E8M0: the block is multiplied by 2^(byte - 127). A block more
 * than 7 steps above the reference does not fit (too_big). One below it counts as zero.
 */
`default_nettype none

module aigaio_npu_operands (
    input  wire              clk,

    // Settings of the layer
    input  wire [2:0]        a_type,
    input  wire [2:0]        w_type,
    input  wire              a_mx,      // activations have scale bytes
    input  wire              w_mx,      // weights have scale bytes
    input  wire [7:0]        a_ref,
    input  wire [7:0]        w_ref,

    // The two words, and what they are
    input  wire [63:0]       a_word,
    input  wire [63:0]       w_word,
    input  wire              mac,
    input  wire              hdr,
    input  wire              clr,       // with hdr: start of a layer, forget the old scales
    input  wire              a_zero,    // padding: use zero activations
    input  wire signed [3:0] lane,
    input  wire              half,      // which 4-bit weight, with 8-bit activations

    // To the array
    output wire [159:0]      a,         // two copies: for columns 0-3 and 4-7
    output wire [319:0]      w,         // four copies, for two rows each
    output reg  [7:0]        a_live,    // lanes whose activation is not zero
    output reg               ofs_en,    // new block scales for the array, one clock after hdr:
    output reg  [23:0]       a_ofs,
    output reg  [23:0]       w_ofs,
    output wire              too_big
);

  wire wide = w_type[2] & ~a_type[2];   // 4-bit weights with 8-bit activations

  wire [63:0] a_shifted;
  wire [7:0]  in_image;
  wire [79:0] a_next, w_next;
  wire [7:0]  a_live_next;
  wire [23:0] a_ofs_next, w_ofs_next;
  wire [7:0]  a_low, w_low, a_high, w_high;
  reg  [7:0]  a_flush, w_flush;

  genvar i;
  generate
    for (i = 0; i < 8; i = i + 1) begin : g
      // Lane shift
      wire signed [4:0] from = $signed({1'b0, i[3:0]}) + lane;
      assign in_image[i]       = ~a_zero & (from[4:3] == 2'b00);
      assign a_shifted[8*i+:8] = a_word[{from[2:0], 3'd0}+:8];

      // Operands
      aigaio_npu_decode u_a (
          .dtype(a_type), .wide(1'b0), .half(1'b0), .swap(1'b0),
          .zero(~in_image[i] | a_flush[i]), .data(a_shifted[8*i+:8]), .q(a_next[10*i+:10]));
      aigaio_npu_decode u_w (
          .dtype(w_type), .wide(wide), .half(half), .swap(1'b1),
          .zero(w_flush[i]), .data(w_word[8*i+:8]), .q(w_next[10*i+:10]));
      assign a_live_next[i] = |a_next[10*i+:8];

      // Block scales
      wire [8:0] a_dist = {1'b0, a_shifted[8*i+:8]} - {1'b0, a_ref};
      wire [8:0] w_dist = {1'b0, w_word[8*i+:8]} - {1'b0, w_ref};
      wire       a_use  = a_mx & ~clr & in_image[i];
      wire       w_use  = w_mx & ~clr;
      assign a_low[i]  = a_use & a_dist[8];
      assign w_low[i]  = w_use & w_dist[8];
      assign a_high[i] = a_use & ~a_dist[8] & |a_dist[7:3];
      assign w_high[i] = w_use & ~w_dist[8] & |w_dist[7:3];
      assign a_ofs_next[3*i+:3] = a_use ? a_dist[2:0] : 3'd0;
      assign w_ofs_next[3*i+:3] = w_use ? w_dist[2:0] : 3'd0;
    end
  endgenerate

  assign too_big = hdr & (|a_high | |w_high);

  // The scales of a block arrive while the previous block's last product is still on its
  // way to the accumulators, so the array takes them one clock later.
  always @(posedge clk) ofs_en <= hdr;

  wire clk_mac, clk_hdr;
  aigaio_npu_clkgate u_gate_mac (.clk(clk), .en(mac),   .gclk(clk_mac));
  aigaio_npu_clkgate u_gate_hdr (.clk(clk), .en(hdr),   .gclk(clk_hdr));

  always @(posedge clk_mac) a_live <= a_live_next;

  // An operand goes to 8 PEs. The copies keep the wires short and fast.
  generate
    for (i = 0; i < 4; i = i + 1) begin : copy
      (* keep *) reg [79:0] w_q;
      always @(posedge clk_mac) w_q <= w_next;
      assign w[80*i+:80] = w_q;
      if (i < 2) begin : of_a
        (* keep *) reg [79:0] a_q;
        always @(posedge clk_mac) a_q <= a_next;
        assign a[80*i+:80] = a_q;
      end
    end
  endgenerate

  always @(posedge clk_hdr) begin
    a_flush <= a_low;
    w_flush <= w_low;
    a_ofs   <= a_ofs_next;
    w_ofs   <= w_ofs_next;
  end

endmodule
