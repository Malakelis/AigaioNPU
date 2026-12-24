/*
 * AigaioNPU 8x8 - sequencer
 * Copyright (c) 2026 Anthony Georgis
 * SPDX-License-Identifier: Apache-2.0
 *
 * Runs a program: a chain of layers in memory, four 64-bit words each (docs/program.md).
 * One loop nest covers convolutions, matrix products and pooling:
 *
 *   for y, for x                  output position (all 8 lanes at once)
 *     for g                       group of 8 output channels = one pass of the array
 *       for ky, for kx            kernel position
 *         for c                   input channel: one MAC beat each
 *       8 parameter words         read the 8 columns
 *
 * It issues one memory access per stream and clock and never waits, so the run time of a
 * program is known exactly before it starts. There is no multiplier: the software works
 * out the address steps.
 */
`default_nettype none

module aigaio_npu_seq (
    input  wire              clk,
    input  wire              rst_n,

    input  wire              start,       // run the program at start_addr
    input  wire [11:0]       start_addr,
    output wire              busy,
    output reg  [31:0]       cycles,      // clocks the program has taken

    // Memory reads
    output wire              a_re,
    output reg  [11:0]       a_addr,
    input  wire [63:0]       a_word,
    output wire              w_re,
    output reg  [11:0]       w_addr,

    // What the words are, in step with the read data
    output reg               mac,         // operands
    output reg               first,       //   the first of a pass
    output reg               hdr,         // block scales
    output reg               clr,         //   none yet, forget the old ones
    output reg               prm,         // column parameters
    output reg  [2:0]        prm_col,
    output reg               a_zero,      // the activations are padding
    output reg  signed [3:0] lane,
    output reg               half,

    // Settings of the layer
    output wire              layer_start,
    output wire [2:0]        a_type,
    output wire [2:0]        w_type,
    output wire [2:0]        o_type,
    output wire              a_mx,
    output wire              w_mx,
    output wire [7:0]        a_ref,
    output wire [7:0]        w_ref,
    output wire [11:0]       o_base
);

  localparam IDLE = 3'd0, FETCH = 3'd1, SETUP = 3'd2, HDR = 3'd3, MAC = 3'd4, PRM = 3'd5, DRAIN = 3'd6;

  reg [2:0]  state;
  reg [4:0]  step;                        // clocks spent in FETCH, SETUP, PRM or DRAIN
  reg [11:0] pc;

  // ---- Layer description. Counts are stored minus one. ----

  reg  [63:0] d0, d1, d2, d3;
  wire [5:0]  d_sel  = 6'd1 << step;      // word n arrives at step n + 2
  wire [3:0]  d_load = (state == FETCH) ? d_sel[5:2] : 4'd0;
  wire [3:0]  d_clk;
  genvar i;
  generate
    for (i = 0; i < 4; i = i + 1) begin : g
      aigaio_npu_clkgate u_gate (.clk(clk), .en(d_load[i]), .gclk(d_clk[i]));
    end
  endgenerate
  always @(posedge d_clk[0]) d0 <= a_word;
  always @(posedge d_clk[1]) d1 <= a_word;
  always @(posedge d_clk[2]) d2 <= a_word;
  always @(posedge d_clk[3]) d3 <= a_word;

  assign      a_type  = d0[2:0];
  assign      w_type  = d0[5:3];
  assign      o_type  = d0[8:6];
  assign      a_mx    = d0[9];            // activations have block scales
  assign      w_mx    = d0[10];           // weights have block scales
  wire        w_keep  = d0[11];           // the same weights for every kernel position
  wire        last    = d0[12];           // end of the program
  wire [1:0]  drains  = d0[15:14];        // read the columns this many times
  assign      a_ref   = d0[23:16];
  assign      w_ref   = d0[31:24];
  wire [11:0] w_base  = d0[43:32];
  assign      o_base  = d0[55:44];

  wire [11:0] a_base  = d1[11:0];         // first kernel row, pixel column 0
  wire [11:0] a_pix   = d1[23:12];        // from pixel to pixel
  wire [11:0] a_row   = d1[35:24];        // from kernel row to kernel row
  wire [11:0] a_rows  = d1[47:36];        // from output row to output row
  wire [11:0] a_grp   = d1[59:48];        // from group to group (0: all groups see all channels)

  wire [9:0]  n_c     = d2[9:0];
  wire [5:0]  n_kx    = d2[15:10];
  wire [5:0]  n_ky    = d2[21:16];
  wire [6:0]  n_grp   = d2[28:22];
  wire [5:0]  n_x     = d2[34:29];
  wire [9:0]  n_y     = d2[44:35];

  wire [5:0]  strip   = d3[5:0];          // pixels per lane
  wire [9:0]  height  = d3[15:6];         // input rows
  wire [1:0]  sx      = d3[17:16];        // strides
  wire [1:0]  sy      = d3[19:18];
  wire [10:0] y_first = d3[30:20];        // row of the first kernel row, negative with padding
  wire [11:0] x_off   = d3[42:31];        // the first kernel column: address offset,
  wire [5:0]  x_col   = d3[48:43];        //   pixel column within a strip
  wire [3:0]  x_lane  = d3[52:49];        //   and lane shift

  wire mode4 = a_type[2];
  wire wide  = w_type[2] & ~a_type[2];
  wire mx    = a_mx | w_mx;

  // ---- Where we are ----

  reg [9:0]  c;
  reg [5:0]  kx, ky, x;
  reg [6:0]  grp;
  reg [9:0]  y;
  reg        fresh;                       // no MAC beat in this pass yet
  reg        half_now;                    // the second 4-bit weight of a byte is next
  reg        finished;                    // this was the last pass

  reg [11:0] row0,   row;                 // address of pixel column 0: first / current kernel row
  reg [10:0] y0,     yk;                  // its row number
  reg [11:0] off0,   off;                 // first / current kernel column: address offset
  reg [5:0]  col0,   col;                 //   pixel column within the strip
  reg [3:0]  lane0,  lane_now;            //   lane shift
  reg [11:0] grp_off;
  reg [11:0] w_grp;                       // first weight of the group

  wire last_c   = (c == n_c);
  wire last_kx  = (kx == n_kx);
  wire last_ky  = (ky == n_ky);
  wire last_grp = (grp == n_grp);
  wire last_x   = (x == n_x);
  wire last_y   = (y == n_y);
  wire last_prm = (step == {drains, 3'd7});
  wire blk_end  = mode4 ? &c[3:0] : &c[4:0];          // 32 elements
  wire row_zero = yk[10] | (yk[9:0] > height);        // above or below the image

  // One pixel to the right. At the end of a strip that is the next lane's first pixel.
  wire        move0    = (state == PRM);              // between passes: move the kernel itself
  wire [11:0] off_from = move0 ? off0 : off;
  wire [5:0]  col_from = move0 ? col0 : col;
  wire [3:0]  lane_from = move0 ? lane0 : lane_now;
  wire        wrap     = (col_from == strip);
  wire [11:0] off_next = wrap ? 12'd0 : off_from + a_pix;
  wire [5:0]  col_next = wrap ? 6'd0 : col_from + 6'd1;
  wire [3:0]  lane_next = lane_from + {3'd0, wrap};

  wire [11:0] row_next = row + a_row;

  // The address of the next pass is worked out while the parameters are being read
  wire aim_row  = (state == SETUP && step == 5'd1) || (state == PRM && step == 5'd4);
  wire aim_addr = (state == SETUP && step == 5'd2) || (state == PRM && step == 5'd5);

  always @(posedge clk) begin
    step <= step + 5'd1;

    case (state)
      IDLE: begin
        step   <= 5'd0;
        pc     <= start_addr;
        a_addr <= start_addr;
        if (start) state <= FETCH;
      end

      FETCH: begin
        a_addr <= a_addr + 12'd1;
        if (step == 5'd5) begin
          step  <= 5'd0;
          pc    <= pc + 12'd4;
          state <= SETUP;
        end
      end

      SETUP: begin
        if (step == 5'd0) begin
          {c, kx, ky, grp, x, y} <= 45'd0;
          row0  <= a_base;
          y0    <= y_first;
          off0  <= x_off;
          col0  <= x_col;
          lane0 <= x_lane;
          grp_off  <= 12'd0;
          w_addr   <= w_base;
          w_grp    <= w_base;
          fresh    <= 1'b1;
          half_now <= 1'b0;
          finished <= 1'b0;
        end
        if (step == 5'd2) state <= mx ? HDR : MAC;
      end

      HDR: begin
        a_addr <= a_addr + {11'd0, a_mx};
        w_addr <= w_addr + {11'd0, w_mx};
        state  <= MAC;
      end

      MAC: begin
        fresh    <= 1'b0;
        half_now <= wide & ~half_now & ~last_c;
        a_addr   <= a_addr + 12'd1;
        c        <= c + 10'd1;
        if (~wide | half_now | last_c) w_addr <= w_addr + 12'd1;
        if (mx & blk_end) state <= HDR;

        if (last_c) begin                              // next pixel
          c     <= 10'd0;
          state <= mx ? HDR : MAC;
          kx    <= last_kx ? 6'd0 : kx + 6'd1;
          {off, col, lane_now} <= last_kx ? {off0, col0, lane0} : {off_next, col_next, lane_next};
          a_addr <= (last_kx ? row_next : row) + (last_kx ? off0 : off_next);
          if (last_kx) begin                           // next kernel row
            ky  <= last_ky ? 6'd0 : ky + 6'd1;
            row <= row_next;
            yk  <= yk + 11'd1;
          end
          if (last_kx & last_ky) begin
            step  <= 5'd0;
            state <= PRM;
          end else if (w_keep) w_addr <= w_grp;
        end
      end

      PRM: begin
        w_addr <= w_addr + 12'd1;
        if (last_grp && step < {3'd0, sx}) {off0, col0, lane0} <= {off_next, col_next, lane_next};
        if (step == 5'd3) begin
          grp     <= last_grp ? 7'd0 : grp + 7'd1;
          grp_off <= last_grp ? 12'd0 : grp_off + a_grp;
          if (last_grp) begin
            x <= last_x ? 6'd0 : x + 6'd1;
            if (last_x) begin
              {off0, col0, lane0} <= {x_off, x_col, x_lane};
              y        <= y + 10'd1;
              row0     <= row0 + a_rows;
              y0       <= y0 + {9'd0, sy};
              finished <= last_y;
            end
          end
        end
        if (last_prm) begin
          step  <= 5'd0;
          fresh <= 1'b1;
          state <= finished ? DRAIN : mx ? HDR : MAC;
          w_grp <= w_addr + 12'd1;
          if (grp == 7'd0) begin                       // all groups done: weights from the start
            w_addr <= w_base;
            w_grp  <= w_base;
          end
        end
      end

      DRAIN: begin                                     // until the last output is written
        a_addr <= pc;
        if (step == 5'd5) begin
          step  <= 5'd0;
          state <= last ? IDLE : FETCH;
        end
      end

      default: state <= IDLE;
    endcase

    if (aim_row) begin
      row <= row0 + grp_off;
      yk  <= y0;
      {off, col, lane_now} <= {off0, col0, lane0};
    end
    if (aim_addr) a_addr <= row + off;

    if (!rst_n) state <= IDLE;
  end

  // ---- Outputs ----

  assign busy        = (state != IDLE);
  assign layer_start = (state == SETUP) && (step == 5'd0);
  assign a_re = (state == FETCH && !step[2]) || (~row_zero & (state == MAC || (state == HDR && a_mx)));
  assign w_re = (state == MAC) || (state == PRM) || (state == HDR && w_mx);

  // The tags take two clocks, like the data
  reg        mac_1, hdr_1, prm_1, clr_1, first_1, a_zero_1, half_1;
  reg [3:0]  lane_1;
  reg [2:0]  prm_col_1;
  always @(posedge clk) begin
    mac_1 <= rst_n & (state == MAC);
    hdr_1 <= rst_n & (state == HDR || layer_start);
    prm_1 <= rst_n & (state == PRM);
    {mac, hdr, prm} <= {3{rst_n}} & {mac_1, hdr_1, prm_1};

    {clr_1, first_1, a_zero_1, half_1, lane_1, prm_col_1} <= {layer_start, fresh, row_zero, half_now, lane_now, step[2:0]};
    {clr, first, a_zero, half, lane, prm_col} <= {clr_1, first_1, a_zero_1, half_1, lane_1, prm_col_1};

    if (!rst_n || (start && !busy)) cycles <= 32'd0;
    else if (busy)                  cycles <= cycles + 32'd1;
  end

endmodule
