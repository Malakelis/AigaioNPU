/*
 * AigaioNPU - job sequencer: streams FIFO words into the 2x2 array
 * Copyright (c) 2026 Anthony Georgis
 * SPDX-License-Identifier: Apache-2.0
 *
 * One FIFO word is one step of C = A x W:  {w1, w0, a1, a0}, a0 in the low byte.
 * Row 1 and column 1 are delayed by one beat here, which gives the diagonal wave
 * the array expects. That lets a new step start every beat (8 clocks for INT8,
 * 4 for INT4); the Tiny Tapeout top holds each step for two beats instead.
 *
 * If the FIFO runs dry mid-job, bubbles go through the array and results stay correct.
 */
`default_nettype none

module aigaio_feeder (
    input  wire        clk,
    input  wire        rst_n,

    // job control
    input  wire        start,       // pulse; ignored while busy
    input  wire [6:0]  len,         // steps in the job (K), 1..127
    input  wire        int4,        // 1 = INT4 activations
    output reg         busy,
    output reg         done,        // one-clock pulse; accumulators are final

    // FIFO read side
    input  wire        word_valid,
    output wire        word_ready,
    input  wire [31:0] word,        // {w1, w0, a1, a0}
    input  wire [7:0]  word_sh,     // MX offsets for this word: {w1, w0, a1, a0}, 2 bits each

    // to aigaio_array_mx
    output wire        acc_clr,
    output reg  [2:0]  bit_idx,
    output wire        last_bit,
    output reg  [7:0]  a0, a1, w0, w1,
    output reg  [1:0]  a0_sh, a1_sh, w0_sh, w1_sh,
    output reg         a0_valid, a1_valid
);

  // Beats from the last step entering the feeder to PE11 finishing it
  localparam [2:0] DRAIN_BEATS = 3'd4;

  reg       int4_q;
  reg [6:0] remaining;
  reg [2:0] drain;
  reg [7:0] a1_next, w1_next;       // row 1 / column 1, waiting one beat
  reg [1:0] a1_sh_next, w1_sh_next;

  wire go = start && !busy;
  assign acc_clr    = go;
  assign last_bit   = busy && (int4_q ? (bit_idx == 3'd3) : (bit_idx == 3'd7));
  assign word_ready = last_bit && (remaining != 7'd0);
  wire take = word_ready && word_valid;

  always @(posedge clk) begin
    if (!rst_n) begin
      busy <= 1'b0;  done <= 1'b0;  int4_q <= 1'b0;
      remaining <= 7'd0;  drain <= 3'd0;  bit_idx <= 3'd0;
      a0_valid <= 1'b0;  a1_valid <= 1'b0;
      a0 <= 8'd0; a1 <= 8'd0; w0 <= 8'd0; w1 <= 8'd0;
      a0_sh <= 2'd0; a1_sh <= 2'd0; w0_sh <= 2'd0; w1_sh <= 2'd0;
      a1_next <= 8'd0; w1_next <= 8'd0;
      a1_sh_next <= 2'd0; w1_sh_next <= 2'd0;
    end else begin
      done <= 1'b0;

      if (go) begin
        busy      <= 1'b1;
        int4_q    <= int4;
        remaining <= len;
        drain     <= DRAIN_BEATS;
        bit_idx   <= 3'd0;
      end else if (busy) begin
        bit_idx <= last_bit ? 3'd0 : bit_idx + 3'd1;

        if (last_bit) begin
          // Row 0 / column 0: straight from the FIFO, or a bubble
          a0_valid <= take;
          if (take) begin
            {w0, a0}               <= {word[23:16], word[7:0]};
            {w1_next, a1_next}     <= {word[31:24], word[15:8]};
            {w0_sh, a0_sh}         <= {word_sh[5:4], word_sh[1:0]};
            {w1_sh_next, a1_sh_next} <= {word_sh[7:6], word_sh[3:2]};
            remaining              <= remaining - 7'd1;
          end

          // Row 1 / column 1: the same word, one beat later
          a1_valid       <= a0_valid;
          {w1, a1}       <= {w1_next, a1_next};
          {w1_sh, a1_sh} <= {w1_sh_next, a1_sh_next};

          if (remaining == 7'd0) begin
            drain <= drain - 3'd1;
            if (drain == 3'd1) begin
              busy <= 1'b0;
              done <= 1'b1;
            end
          end
        end
      end
    end
  end

endmodule

`default_nettype wire
