/*
 * AigaioNPU 8x8 - host port
 * Copyright (c) 2026 Anthony Georgis
 * SPDX-License-Identifier: Apache-2.0
 *
 * Bytes in, bytes out, both with valid/ready. Commands, numbers low byte first:
 *
 *   01 addr:2 words:2 data   write words of 8 bytes to memory
 *   02 addr:2 words:2        read them back
 *   03 addr:2                run the program at addr (after the one that is running)
 *   04                       wait until it is done, then send the status
 *   05                       send the status now
 *
 * Status, 8 bytes: flags (bit 0 busy, 1 bank clash, 2 block scale out of range), the
 * number 88 hex, two zero bytes, and the clocks the last program took (4 bytes).
 *
 * Reads and writes also work while a program runs, so the next weights can be on their way.
 */
`default_nettype none

module aigaio_npu_host (
    input  wire        clk,
    input  wire        rst_n,

    input  wire [7:0]  in_data,
    input  wire        in_valid,
    output wire        in_ready,
    output wire [7:0]  out_data,
    output wire        out_valid,
    input  wire        out_ready,

    output wire        h_req,
    output wire        h_we,
    output wire [11:0] h_addr,
    output wire [63:0] h_wdata,
    input  wire        h_gnt,
    input  wire [63:0] h_word,

    output wire        start,
    output wire [11:0] start_addr,
    input  wire        busy,
    input  wire [31:0] cycles,
    input  wire        clash,
    input  wire        too_big
);

  localparam OP = 3'd0, ARGS = 3'd1, WRITE = 3'd2, READ = 3'd3, LOAD = 3'd4, SEND = 3'd5, RUN = 3'd6, WAIT = 3'd7;

  reg [2:0]  state;
  reg [1:0]  op;           // low bits of the command
  reg [2:0]  n;            // byte number
  reg [15:0] addr;         // word address
  reg [15:0] count;        // words left
  reg [63:0] data;         // word being collected or sent

  wire take  = in_valid & in_ready;
  wire give  = out_valid & out_ready;
  wire full  = (state == WRITE) & (n == 3'd7) & in_valid;   // the 8th byte completes a word
  wire start_ok = (state == RUN) & ~busy;

  assign in_ready  = (state == OP) | (state == ARGS) | ((state == WRITE) & (n != 3'd7 | h_gnt));
  assign out_valid = (state == SEND);
  assign out_data  = data[7:0];

  assign h_req   = full | (state == READ);
  assign h_we    = (state == WRITE);
  assign h_addr  = addr[11:0];
  assign h_wdata = {in_data, data[63:8]};

  assign start      = start_ok;
  assign start_addr = addr[11:0];

  // Problems since the last start
  reg [1:0] flags;
  always @(posedge clk)
    if (!rst_n || start) flags <= 2'd0;
    else                 flags <= flags | {too_big, clash & busy};

  wire [63:0] status = {cycles, 16'd0, 8'h88, 5'd0, flags, busy};

  always @(posedge clk) begin
    if (take | give) n <= n + 3'd1;

    case (state)
      OP: begin
        n     <= 3'd0;
        op    <= in_data[1:0];
        count <= 16'd0;
        if (take)
          case (in_data)
            8'h01, 8'h02, 8'h03: state <= ARGS;
            8'h04:               state <= WAIT;
            8'h05: begin
              data  <= status;
              state <= SEND;
            end
            default: ;
          endcase
      end

      ARGS: if (take) begin
        if (!n[1]) addr  <= {in_data, addr[15:8]};
        else       count <= {in_data, count[15:8]};
        if (op == 2'd3 && n == 3'd1) state <= RUN;
        if (n == 3'd3) begin
          n     <= 3'd0;
          state <= (op == 2'd1) ? WRITE : READ;
        end
      end

      WRITE: if (take) begin
        data <= {in_data, data[63:8]};
        if (n == 3'd7) begin
          addr  <= addr + 16'd1;
          count <= count - 16'd1;
          if (count == 16'd1) state <= OP;
        end
      end

      READ: if (h_gnt) begin
        addr  <= addr + 16'd1;
        count <= count - 16'd1;
        state <= LOAD;
      end

      LOAD: begin                                 // the word takes two clocks
        data <= h_word;
        n    <= {2'd0, ~n[0]};
        if (n[0]) state <= SEND;
      end

      SEND: if (give) begin
        data <= {8'd0, data[63:8]};
        if (n == 3'd7) state <= (count == 16'd0) ? OP : READ;
      end

      RUN: if (!busy) state <= OP;

      WAIT: if (!busy) begin
        data  <= status;
        n     <= 3'd0;
        state <= SEND;
      end
    endcase

    if (!rst_n) state <= OP;
  end

endmodule
