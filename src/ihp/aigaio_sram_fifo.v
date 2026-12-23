/*
 * AigaioNPU - 32-bit synchronous FIFO on IHP's open-source two-port SRAM
 * Copyright (c) 2026 Anthony Georgis
 * SPDX-License-Identifier: Apache-2.0
 *
 * Storage is one RM_IHPSG13_2P_64x32_c2 macro: port A writes, port B reads.
 * The SRAM answers one clock after a read, so a 2-entry output buffer prefetches
 * words. rd_data therefore comes from flip-flops, and the FIFO can still move one
 * word per clock. Capacity is 64 words in the SRAM plus 2 in the buffer.
 *
 * A word is written before it is counted, so the two ports never access the same
 * address in the same clock.
 */
`default_nettype none

module aigaio_sram_fifo (
    input  wire        clk,
    input  wire        rst_n,
    input  wire        flush,      // drop everything

    input  wire        wr_valid,
    output wire        wr_ready,
    input  wire [31:0] wr_data,

    output wire        rd_valid,
    input  wire        rd_ready,
    output wire [31:0] rd_data
);

  reg [5:0] wptr, rptr;
  reg [6:0] count;               // words in the SRAM (0..64)
  reg       inflight;            // a read was issued last clock; its data is on sram_q
  reg [1:0] buf_count;           // words in the output buffer (0..2)
  reg [31:0] buf0, buf1;         // buf0 is the oldest

  wire [31:0] sram_q;

  assign wr_ready = !count[6];   // count == 64 means full
  assign rd_valid = (buf_count != 2'd0);
  assign rd_data  = buf0;

  wire push = wr_valid && wr_ready && !flush;
  wire pop  = rd_valid && rd_ready;

  // Buffer occupancy after this clock, before any new read is issued
  wire [1:0] buf_next = buf_count + {1'b0, inflight} - {1'b0, pop};
  wire       fetch    = (count != 7'd0) && (buf_next < 2'd2) && !flush;

  always @(posedge clk) begin
    if (!rst_n || flush) begin
      wptr      <= 6'd0;
      rptr      <= 6'd0;
      count     <= 7'd0;
      inflight  <= 1'b0;
      buf_count <= 2'd0;
    end else begin
      if (push)  wptr <= wptr + 6'd1;
      if (fetch) rptr <= rptr + 6'd1;
      count     <= count + {6'd0, push} - {6'd0, fetch};
      inflight  <= fetch;
      buf_count <= buf_next;
    end
  end

  // Buffer data needs no reset: buf_count says when it is real
  wire [1:0] kept = buf_count - {1'b0, pop};   // words left after the pop
  always @(posedge clk) begin
    if (pop) buf0 <= buf1;
    if (inflight) begin
      if (kept == 2'd0) buf0 <= sram_q;
      else              buf1 <= sram_q;
    end
  end

  wire [31:0] a_dout_unused;

  RM_IHPSG13_2P_64x32_c2 u_sram (
      // Port A: write only
      .A_CLK (clk),
      .A_MEN (push),
      .A_WEN (push),
      .A_REN (1'b0),
      .A_ADDR(wptr),
      .A_DIN (wr_data),
      .A_DLY (1'b1),             // IHP requires the DLY pins tied high
      .A_DOUT(a_dout_unused),
      // Port B: read only
      .B_CLK (clk),
      .B_MEN (fetch),
      .B_WEN (1'b0),
      .B_REN (fetch),
      .B_ADDR(rptr),
      .B_DIN (32'd0),
      .B_DLY (1'b1),
      .B_DOUT(sram_q)
  );

  wire _unused = &{1'b0, a_dout_unused};

endmodule

`default_nettype wire
