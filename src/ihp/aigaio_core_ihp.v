/*
 * AigaioNPU - SRAM-fed core for IHP SG13G2: FIFO -> feeder -> 2x2 MX array
 * Copyright (c) 2026 Anthony Georgis
 * SPDX-License-Identifier: Apache-2.0
 *
 * Load words {w1, w0, a1, a0} at any time, then pulse start with len = K.
 * sh applies to words as they enter the array; hold it steady during a job.
 */
`default_nettype none

module aigaio_core_ihp #(
    parameter ACC_W = 28
) (
    input  wire                    clk,
    input  wire                    rst_n,

    input  wire                    in_valid,
    output wire                    in_ready,
    input  wire [31:0]             in_data,

    input  wire                    start,
    input  wire [6:0]              len,
    input  wire                    int4,
    input  wire [7:0]              sh,
    output wire                    busy,
    output wire                    done,

    // Two's complement. Not declared signed: OpenROAD can't read signed ports in a netlist.
    output wire [ACC_W-1:0]        acc00, acc01, acc10, acc11
);

  wire        word_valid, word_ready;
  wire [31:0] word;

  aigaio_sram_fifo fifo (
      .clk(clk), .rst_n(rst_n), .flush(1'b0),
      .wr_valid(in_valid),   .wr_ready(in_ready),   .wr_data(in_data),
      .rd_valid(word_valid), .rd_ready(word_ready), .rd_data(word)
  );

  wire       acc_clr, last_bit, a0_valid, a1_valid;
  wire [2:0] bit_idx;
  wire [7:0] a0, a1, w0, w1;
  wire [1:0] a0_sh, a1_sh, w0_sh, w1_sh;

  aigaio_feeder feeder (
      .clk(clk), .rst_n(rst_n),
      .start(start), .len(len), .int4(int4), .busy(busy), .done(done),
      .word_valid(word_valid), .word_ready(word_ready), .word(word), .word_sh(sh),
      .acc_clr(acc_clr), .bit_idx(bit_idx), .last_bit(last_bit),
      .a0(a0), .a1(a1), .w0(w0), .w1(w1),
      .a0_sh(a0_sh), .a1_sh(a1_sh), .w0_sh(w0_sh), .w1_sh(w1_sh),
      .a0_valid(a0_valid), .a1_valid(a1_valid)
  );

  aigaio_array_mx #(.ACC_W(ACC_W)) array (
      .clk(clk), .rst_n(rst_n), .acc_clr(acc_clr), .bit_idx(bit_idx), .last_bit(last_bit),
      .a0_in(a0), .a0_sh(a0_sh), .a0_valid(a0_valid),
      .a1_in(a1), .a1_sh(a1_sh), .a1_valid(a1_valid),
      .w0_in(w0), .w0_sh(w0_sh),
      .w1_in(w1), .w1_sh(w1_sh),
      .acc00(acc00), .acc01(acc01), .acc10(acc10), .acc11(acc11)
  );

endmodule

`default_nettype wire
